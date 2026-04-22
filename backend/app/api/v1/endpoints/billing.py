"""
Billing API endpoints.

Endpoint summary
----------------
GET  /billing/plans             List available plans with features and pricing
GET  /billing/subscription      Current company subscription state
POST /billing/checkout          Create a Stripe Checkout Session → returns URL
POST /billing/portal            Create a Stripe Billing Portal Session → returns URL
POST /billing/cancel            Schedule subscription cancellation at period end
POST /billing/webhook           Stripe webhook receiver (not in OpenAPI schema)

Checkout flow
-------------
1. Frontend calls POST /billing/checkout with price_id + redirect URLs
2. Backend creates / retrieves Stripe Customer for the company, then creates
   a Checkout Session.
3. Returns {checkout_url, session_id} — frontend redirects the user to checkout_url.
4. User completes payment on Stripe's hosted page.
5. Stripe fires checkout.session.completed → webhook handler updates DB.
6. Frontend polls GET /billing/subscription to confirm plan upgrade.

Billing portal flow
-------------------
1. Frontend calls POST /billing/portal with a return_url.
2. Backend creates a Billing Portal Session for the company's Stripe Customer.
3. Returns {portal_url} — frontend redirects the user there.
4. User manages their subscription on Stripe's portal.
5. Stripe fires webhook events on any changes.

Webhook security
----------------
The webhook endpoint does NOT use JWT auth — it is a server-to-server call
from Stripe.  The HMAC-SHA256 signature in the `Stripe-Signature` header is
verified before any DB write is performed.  The raw request body must be read
before JSON parsing; FastAPI's `Request.body()` is used for this purpose.
"""
import logging
from typing import List, Optional

import stripe
from fastapi import APIRouter, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import CurrentCompanyUser, DBSession
from app.core.plans import PLANS, get_plan
from app.models.company import Company
from app.models.processed_webhook_event import ProcessedWebhookEvent
from app.models.subscription import Subscription
from app.schemas.billing import (
    CancelResponse,
    CheckoutRequest,
    CheckoutResponse,
    PlanInfo,
    PlansResponse,
    PortalRequest,
    PortalResponse,
    SubscriptionResponse,
)
from app.services.stripe_service import stripe_service
from app.services.subscription_service import SubscriptionService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/billing", tags=["billing"])


# ── Internal helpers ──────────────────────────────────────────────────────────

async def _get_company(db: AsyncSession, company_id) -> Company:
    result = await db.execute(select(Company).where(Company.id == company_id))
    company = result.scalar_one_or_none()
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


def _build_subscription_response(sub: Subscription) -> SubscriptionResponse:
    plan = get_plan(sub.plan)
    return SubscriptionResponse(
        id=sub.id,
        plan=sub.plan,
        status=sub.status,
        stripe_customer_id=sub.stripe_customer_id,
        stripe_subscription_id=sub.stripe_subscription_id,
        current_period_end=sub.current_period_end,
        trial_end=sub.trial_end,
        cancel_at_period_end=sub.cancel_at_period_end,
        canceled_at=sub.canceled_at,
        is_active=sub.is_active,
        is_paid=sub.is_paid,
        is_past_due=sub.is_past_due,
        sync_interval_minutes=plan.sync_interval_minutes,
        max_connections=plan.max_connections,
    )


# ── GET /billing/plans ────────────────────────────────────────────────────────

@router.get(
    "/plans",
    response_model=PlansResponse,
    summary="List available subscription plans",
)
async def list_plans(
    current_user: CurrentCompanyUser,
    db: DBSession,
) -> PlansResponse:
    """
    Returns all available plans with features, pricing, and sync intervals.
    The `is_current` flag is set on whichever plan the company currently holds.
    """
    sub_service = SubscriptionService(db)
    sub = await sub_service.get_or_create_free(current_user.company_id, current_user.id)

    plan_list: List[PlanInfo] = [
        PlanInfo(
            name=p.name,
            display_name=p.display_name,
            sync_interval_minutes=p.sync_interval_minutes,
            max_connections=p.max_connections,
            monthly_price_usd=p.monthly_price_usd,
            features=p.features,
            is_current=(p.name == sub.plan),
        )
        for p in PLANS.values()
    ]
    return PlansResponse(plans=plan_list, current_plan=sub.plan)


# ── GET /billing/subscription ─────────────────────────────────────────────────

@router.get(
    "/subscription",
    response_model=SubscriptionResponse,
    summary="Current subscription state",
)
async def get_subscription(
    current_user: CurrentCompanyUser,
    db: DBSession,
) -> SubscriptionResponse:
    """
    Returns the current company's subscription plan, status, and billing details.
    Creates a free subscription row if the company has never had one.
    """
    sub_service = SubscriptionService(db)
    sub = await sub_service.get_or_create_free(current_user.company_id, current_user.id)
    return _build_subscription_response(sub)


# ── POST /billing/checkout ────────────────────────────────────────────────────

@router.post(
    "/checkout",
    response_model=CheckoutResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a Stripe Checkout Session",
)
async def create_checkout_session(
    payload: CheckoutRequest,
    current_user: CurrentCompanyUser,
    db: DBSession,
) -> CheckoutResponse:
    """
    Create a Stripe Checkout Session for the authenticated company.

    The frontend should redirect the user to `checkout_url`.  On success
    Stripe redirects to `success_url`; on abandonment to `cancel_url`.

    A Stripe Customer is created on the first checkout — subsequent upgrades
    re-use the existing customer so payment methods are remembered.
    """
    company = await _get_company(db, current_user.company_id)
    sub_service = SubscriptionService(db)

    stripe_customer_id = await stripe_service.get_or_create_customer(
        company, current_user, sub_service
    )

    try:
        session = await stripe_service.create_checkout_session(
            stripe_customer_id=stripe_customer_id,
            price_id=payload.price_id,
            company_id=str(current_user.company_id),
            success_url=payload.success_url,
            cancel_url=payload.cancel_url,
        )
    except stripe.error.InvalidRequestError as exc:
        logger.warning(
            "Invalid Checkout request | company_id=%s | error=%s",
            current_user.company_id,
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc.user_message or exc),
        ) from exc
    except stripe.error.StripeError as exc:
        logger.error(
            "Stripe error during checkout | company_id=%s | error=%s",
            current_user.company_id,
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Payment service error — please try again",
        ) from exc

    return CheckoutResponse(checkout_url=session.url, session_id=session.id)


# ── POST /billing/portal ──────────────────────────────────────────────────────

@router.post(
    "/portal",
    response_model=PortalResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a Stripe Billing Portal Session",
)
async def create_portal_session(
    payload: PortalRequest,
    current_user: CurrentCompanyUser,
    db: DBSession,
) -> PortalResponse:
    """
    Create a Stripe Billing Portal Session for the authenticated company.

    The frontend redirects the user to `portal_url`.  From there the user
    can cancel, change plan, update payment method, and download invoices —
    all without any custom UI on our side.

    Requires the company to already have a Stripe Customer (i.e. they must
    have gone through checkout at least once).
    """
    sub_service = SubscriptionService(db)
    sub = await sub_service.get_or_create_free(current_user.company_id, current_user.id)

    if not sub.stripe_customer_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No billing account found. Please subscribe to a plan first.",
        )

    try:
        portal = await stripe_service.create_billing_portal_session(
            stripe_customer_id=sub.stripe_customer_id,
            return_url=payload.return_url,
        )
    except stripe.error.StripeError as exc:
        logger.error(
            "Stripe portal error | company_id=%s | error=%s",
            current_user.company_id,
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Payment service error — please try again",
        ) from exc

    return PortalResponse(portal_url=portal.url)


# ── POST /billing/cancel ──────────────────────────────────────────────────────

@router.post(
    "/cancel",
    response_model=CancelResponse,
    summary="Cancel subscription at end of billing period",
)
async def cancel_subscription(
    current_user: CurrentCompanyUser,
    db: DBSession,
) -> CancelResponse:
    """
    Schedule the company's subscription for cancellation at the end of the
    current billing period.

    The user retains access to the paid plan until `current_period_end`.
    After that, Stripe fires `customer.subscription.deleted` and the webhook
    handler downgrades the company to the free plan.
    """
    sub_service = SubscriptionService(db)
    sub = await sub_service.get_for_company(current_user.company_id)

    if not sub or not sub.stripe_subscription_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active paid subscription to cancel.",
        )

    if sub.cancel_at_period_end:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Subscription is already scheduled for cancellation.",
        )

    try:
        stripe_sub = await stripe_service.cancel_subscription(sub.stripe_subscription_id)
    except stripe.error.StripeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Payment service error — please try again",
        ) from exc

    sub.cancel_at_period_end = True
    db.add(sub)

    return CancelResponse(
        cancel_at_period_end=True,
        current_period_end=sub.current_period_end,
        message=(
            f"Subscription will be cancelled on "
            f"{sub.current_period_end.date() if sub.current_period_end else 'period end'}. "
            "You retain access until then."
        ),
    )


# ── POST /billing/webhook ─────────────────────────────────────────────────────

@router.post("/webhook", include_in_schema=False)
async def stripe_webhook(
    request: Request,
    db: DBSession,
    stripe_signature: str = Header(alias="stripe-signature", default=""),
) -> dict:
    """
    Receive and process Stripe webhook events.

    Authentication
    --------------
    JWT is intentionally NOT required.  Stripe calls this endpoint
    server-to-server and signs the raw request body with the
    STRIPE_WEBHOOK_SECRET (HMAC-SHA256).  The signature is verified before
    any DB write is performed.

    Events handled
    --------------
    checkout.session.completed        — subscription started; update plan
    customer.subscription.updated     — plan or status changed
    customer.subscription.deleted     — subscription ended; downgrade to free
    invoice.payment_succeeded         — payment received; extend period
    invoice.payment_failed            — payment failed; mark past_due
    """
    body = await request.body()

    try:
        event = stripe_service.construct_webhook_event(body, stripe_signature)
    except stripe.error.SignatureVerificationError:
        logger.warning("Stripe webhook signature verification failed")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook signature",
        )
    except Exception as exc:
        logger.error("Stripe webhook parse error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed webhook payload",
        )

    logger.info("Stripe webhook | event_type=%s | event_id=%s", event["type"], event["id"])

    # ── Idempotency guard ─────────────────────────────────────────────────────
    # Insert a ProcessedWebhookEvent row before touching any subscription data.
    # The UNIQUE constraint on event_id means a second delivery of the same
    # event will raise IntegrityError here, which we catch and treat as a
    # no-op so Stripe gets its expected 200.
    from sqlalchemy.exc import IntegrityError
    try:
        db.add(ProcessedWebhookEvent(event_id=event["id"], event_type=event["type"]))
        await db.flush()
    except IntegrityError:
        await db.rollback()
        logger.info("Stripe webhook duplicate | event_id=%s — skipping", event["id"])
        return {"ok": True, "duplicate": True}

    event_type: str = event["type"]
    data = event["data"]["object"]

    try:
        if event_type == "checkout.session.completed":
            await _handle_checkout_completed(data, db)

        elif event_type in ("customer.subscription.updated", "customer.subscription.created"):
            await _handle_subscription_updated(data, db)

        elif event_type == "customer.subscription.deleted":
            await _handle_subscription_deleted(data, db)

        elif event_type == "invoice.payment_failed":
            await _handle_payment_failed(data, db)

        elif event_type == "invoice.payment_succeeded":
            await _handle_payment_succeeded(data, db)

        else:
            logger.debug("Stripe webhook ignored | event_type=%s", event_type)

    except Exception:
        logger.exception(
            "Stripe webhook handler error | event_type=%s | event_id=%s",
            event_type,
            event["id"],
        )
        # Return 200 to prevent Stripe from retrying an event that
        # failed due to a bug rather than a transient error.
        # The error is logged for manual investigation.

    return {"ok": True}


# ── Webhook event handlers ────────────────────────────────────────────────────

async def _handle_checkout_completed(session: dict, db: AsyncSession) -> None:
    """
    checkout.session.completed — a new subscription has been purchased.

    The subscription object is embedded (or linked) in the session.
    We fetch the full Stripe Subscription to get billing cycle details.
    """
    subscription_id: str = session.get("subscription", "")
    if not subscription_id:
        logger.warning("checkout.session.completed with no subscription_id")
        return

    company_id: str = (session.get("metadata") or {}).get("company_id", "")
    if not company_id:
        logger.warning("checkout.session.completed with no company_id in metadata")
        return

    company = await _get_company_by_id_str(company_id, db)
    if not company:
        return

    stripe_sub = await stripe_service.retrieve_subscription(subscription_id)
    sub_service = SubscriptionService(db)
    await sub_service.apply_stripe_subscription(company, stripe_sub)


async def _handle_subscription_updated(stripe_sub_data: dict, db: AsyncSession) -> None:
    """
    customer.subscription.updated / created — plan or status changed.

    Stripe sends a full Subscription object; we sync it to our DB.
    We identify the tenant by `metadata.company_id` on the subscription.
    """
    company_id: str = (stripe_sub_data.get("metadata") or {}).get("company_id", "")
    stripe_sub_id: str = stripe_sub_data.get("id", "")

    company = await _resolve_company(company_id, stripe_sub_id, db)
    if not company:
        return

    # Construct a typed Subscription object from the raw dict
    stripe_sub = stripe.Subscription.construct_from(
        stripe_sub_data, stripe.api_key
    )
    sub_service = SubscriptionService(db)
    await sub_service.apply_stripe_subscription(company, stripe_sub)


async def _handle_subscription_deleted(stripe_sub_data: dict, db: AsyncSession) -> None:
    """
    customer.subscription.deleted — subscription ended (either expired after
    cancellation or payment failed after grace period).

    Downgrade the company to the free plan.
    """
    company_id: str = (stripe_sub_data.get("metadata") or {}).get("company_id", "")
    stripe_sub_id: str = stripe_sub_data.get("id", "")

    company = await _resolve_company(company_id, stripe_sub_id, db)
    if not company:
        return

    sub_service = SubscriptionService(db)
    await sub_service.downgrade_to_free(company)


async def _handle_payment_failed(invoice: dict, db: AsyncSession) -> None:
    """
    invoice.payment_failed — a payment attempt failed.

    Mark the subscription as `past_due` so the UI can prompt the user to
    update their payment method.
    """
    stripe_sub_id: str = invoice.get("subscription", "")
    if not stripe_sub_id:
        return

    result = await db.execute(
        select(Subscription).where(Subscription.stripe_subscription_id == stripe_sub_id)
    )
    sub = result.scalar_one_or_none()
    if sub:
        sub.status = "past_due"
        db.add(sub)

        company_result = await db.execute(
            select(Company).where(Company.id == sub.company_id)
        )
        company = company_result.scalar_one_or_none()
        if company:
            company.subscription_status = "past_due"
            db.add(company)

        logger.warning(
            "Payment failed | company_id=%s | stripe_subscription_id=%s",
            sub.company_id,
            stripe_sub_id,
        )


async def _handle_payment_succeeded(invoice: dict, db: AsyncSession) -> None:
    """
    invoice.payment_succeeded — payment received; re-sync the subscription
    to capture updated current_period_end.
    """
    stripe_sub_id: str = invoice.get("subscription", "")
    if not stripe_sub_id:
        return

    result = await db.execute(
        select(Subscription).where(Subscription.stripe_subscription_id == stripe_sub_id)
    )
    sub = result.scalar_one_or_none()
    if not sub:
        return

    try:
        stripe_sub = await stripe_service.retrieve_subscription(stripe_sub_id)
    except stripe.error.StripeError:
        return

    company_result = await db.execute(
        select(Company).where(Company.id == sub.company_id)
    )
    company = company_result.scalar_one_or_none()
    if company:
        sub_service = SubscriptionService(db)
        await sub_service.apply_stripe_subscription(company, stripe_sub)


# ── Webhook helpers ───────────────────────────────────────────────────────────

async def _get_company_by_id_str(company_id_str: str, db: AsyncSession) -> Optional[Company]:
    """Look up a Company by string UUID; returns None (with a warning) on failure."""
    try:
        import uuid
        cid = uuid.UUID(company_id_str)
    except ValueError:
        logger.warning("Invalid company_id in Stripe metadata: %r", company_id_str)
        return None

    result = await db.execute(select(Company).where(Company.id == cid))
    company = result.scalar_one_or_none()
    if company is None:
        logger.warning("Company not found for Stripe event | company_id=%s", company_id_str)
    return company


async def _resolve_company(
    company_id_str: str,
    stripe_sub_id: str,
    db,
) -> "Company | None":
    """
    Resolve the Company for a Stripe event.

    Tries metadata.company_id first (preferred), then falls back to finding
    the Subscription row by stripe_subscription_id.
    """
    if company_id_str:
        return await _get_company_by_id_str(company_id_str, db)

    if stripe_sub_id:
        sub_result = await db.execute(
            select(Subscription).where(
                Subscription.stripe_subscription_id == stripe_sub_id
            )
        )
        sub = sub_result.scalar_one_or_none()
        if sub:
            return await _get_company_by_id_str(str(sub.company_id), db)

    logger.warning(
        "Cannot resolve company for Stripe event | stripe_sub_id=%s", stripe_sub_id
    )
    return None
