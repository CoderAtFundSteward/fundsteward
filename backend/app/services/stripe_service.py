"""
Stripe service — wraps the Stripe Python SDK for FundSteward's billing flows.

Architecture
------------
`StripeService`         — async Stripe API calls (Checkout, Billing Portal,
                          subscription management).  Uses stripe-python ≥ 7.0
                          native async methods (no event-loop blocking).

`SubscriptionService`   — all DB operations for the Subscription model.
                          Keeps the Subscription row and the denormalised
                          Company fields (stripe_customer_id, etc.) in sync.

Both services are used together in the billing endpoint handlers and the
webhook processor.

Stripe best practices applied
------------------------------
* Never handle raw card data — always use Stripe Checkout (hosted page).
* Verify every incoming webhook with `stripe.Webhook.construct_event`.
* Store `company_id` in Stripe metadata on both Customer and Subscription
  so webhooks can map back to our tenants without a DB look-up by
  Stripe subscription ID.
* Use idempotency keys for Customer creation to prevent duplicates on
  network retries.
* Always cancel with `cancel_at_period_end=True` (never immediate) so
  the user retains access until the end of the billing period.
"""
import logging
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

import stripe
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.company import Company
from app.models.subscription import Subscription
from app.models.user import User

logger = logging.getLogger(__name__)

# Configure Stripe once at module load.
# The secret key is only ever read on the server side — never exposed to
# clients or logged.
stripe.api_key = settings.STRIPE_SECRET_KEY


# ─────────────────────────────────────────────────────────────────────────────
# Subscription DB service
# ─────────────────────────────────────────────────────────────────────────────

class SubscriptionService:
    """
    Database operations for the Subscription model.

    All methods stay within the caller's unit-of-work (they call `flush()`
    rather than `commit()`).  The session is committed by FastAPI's `get_db`
    dependency at the end of the request.
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_for_company(self, company_id: UUID) -> Optional[Subscription]:
        result = await self.db.execute(
            select(Subscription).where(Subscription.company_id == company_id)
        )
        return result.scalar_one_or_none()

    async def get_or_create_free(
        self,
        company_id: UUID,
        user_id: Optional[UUID] = None,
    ) -> Subscription:
        """
        Return the existing Subscription row, or create a free-plan one.

        Called when a company is first created and when any billing endpoint
        is accessed for the first time (lazy initialisation).
        """
        sub = await self.get_for_company(company_id)
        if sub:
            return sub

        sub = Subscription(
            company_id=company_id,
            initiated_by_user_id=user_id,
            plan="free",
            status="free",
        )
        self.db.add(sub)
        await self.db.flush()
        logger.info("Created free subscription | company_id=%s", company_id)
        return sub

    async def apply_stripe_subscription(
        self,
        company: Company,
        stripe_sub: "stripe.Subscription",
    ) -> Subscription:
        """
        Upsert the Subscription row and denormalised Company fields from a
        Stripe Subscription object.

        Called by both the checkout webhook and the subscription-updated webhook.
        """
        sub = await self.get_or_create_free(company.id)

        # Map the Stripe Price ID to our plan name
        plan_name = _price_to_plan(stripe_sub)

        sub.plan = plan_name
        sub.stripe_subscription_id = stripe_sub.id
        sub.stripe_price_id = _get_price_id(stripe_sub)
        sub.status = stripe_sub.status
        sub.current_period_start = _ts(stripe_sub.current_period_start)
        sub.current_period_end = _ts(stripe_sub.current_period_end)
        sub.cancel_at_period_end = bool(stripe_sub.cancel_at_period_end)
        sub.canceled_at = _ts(getattr(stripe_sub, "canceled_at", None))
        sub.trial_end = _ts(getattr(stripe_sub, "trial_end", None))

        self.db.add(sub)

        # Keep denormalised Company fields in sync for fast reads without a join
        company.stripe_subscription_id = stripe_sub.id
        company.subscription_status = stripe_sub.status
        self.db.add(company)

        await self.db.flush()
        logger.info(
            "Subscription updated | company_id=%s | plan=%s | status=%s",
            company.id,
            plan_name,
            stripe_sub.status,
        )
        return sub

    async def downgrade_to_free(self, company: Company) -> Subscription:
        """
        Reset the company to the free plan (called on subscription.deleted).

        Does NOT cancel in Stripe — the caller is a webhook handler responding
        to Stripe's own cancellation event.
        """
        sub = await self.get_or_create_free(company.id)

        sub.plan = "free"
        sub.status = "free"
        sub.stripe_subscription_id = None
        sub.stripe_price_id = None
        sub.current_period_start = None
        sub.current_period_end = None
        sub.cancel_at_period_end = False
        sub.canceled_at = datetime.now(timezone.utc)
        sub.trial_end = None

        self.db.add(sub)

        company.stripe_subscription_id = None
        company.subscription_status = "free"
        self.db.add(company)

        await self.db.flush()
        logger.info("Downgraded to free | company_id=%s", company.id)
        return sub

    async def set_stripe_customer_id(
        self,
        company: Company,
        stripe_customer_id: str,
    ) -> None:
        """
        Persist the Stripe Customer ID on both the Subscription row and the
        denormalised Company field.

        Called after creating a new Stripe Customer for a company.
        """
        sub = await self.get_or_create_free(company.id)
        sub.stripe_customer_id = stripe_customer_id
        self.db.add(sub)

        company.stripe_customer_id = stripe_customer_id
        self.db.add(company)

        await self.db.flush()


# ─────────────────────────────────────────────────────────────────────────────
# Stripe API service
# ─────────────────────────────────────────────────────────────────────────────

class StripeService:
    """
    Async wrapper around the Stripe Python SDK.

    Requires stripe-python ≥ 7.0 for native async support (`create_async`,
    `modify_async`, etc.).  All methods are non-blocking and safe to call
    from FastAPI async request handlers.
    """

    # ── Customer management ───────────────────────────────────────────────────

    async def get_or_create_customer(
        self,
        company: Company,
        user: User,
        sub_service: SubscriptionService,
    ) -> str:
        """
        Return the Stripe Customer ID for this company, creating one if needed.

        Idempotency
        -----------
        Uses a deterministic idempotency key (`customer-<company_id>`) so that
        network retries never create duplicate customers.

        Metadata
        --------
        `company_id` is stored in Stripe's customer metadata so that webhooks
        and Stripe dashboard searches can always map back to the tenant.
        """
        if company.stripe_customer_id:
            return company.stripe_customer_id

        customer = await stripe.Customer.create_async(
            name=company.name,
            email=user.email,
            metadata={
                "company_id": str(company.id),
                "company_slug": company.slug,
            },
            idempotency_key=f"customer-{company.id}",
        )
        logger.info(
            "Created Stripe customer | customer_id=%s | company_id=%s",
            customer.id,
            company.id,
        )
        await sub_service.set_stripe_customer_id(company, customer.id)
        return customer.id

    # ── Checkout Session ──────────────────────────────────────────────────────

    async def create_checkout_session(
        self,
        stripe_customer_id: str,
        price_id: str,
        company_id: str,
        success_url: str,
        cancel_url: str,
    ) -> "stripe.checkout.Session":
        """
        Create a Stripe Checkout Session for a subscription purchase.

        The `metadata.company_id` on both the Session and subscription_data
        ensures our webhook handler can resolve the tenant without relying on
        the Stripe Customer ID look-up.

        `allow_promotion_codes=True` lets users apply discount codes without
        any extra implementation on our side.
        """
        session = await stripe.checkout.Session.create_async(
            customer=stripe_customer_id,
            mode="subscription",
            line_items=[{"price": price_id, "quantity": 1}],
            success_url=success_url,
            cancel_url=cancel_url,
            allow_promotion_codes=True,
            billing_address_collection="auto",
            metadata={"company_id": company_id},
            subscription_data={
                "metadata": {"company_id": company_id},
            },
        )
        logger.info(
            "Created Checkout Session | session_id=%s | company_id=%s",
            session.id,
            company_id,
        )
        return session

    # ── Billing Portal ────────────────────────────────────────────────────────

    async def create_billing_portal_session(
        self,
        stripe_customer_id: str,
        return_url: str,
    ) -> "stripe.billing_portal.Session":
        """
        Create a Stripe Billing Portal Session.

        The portal lets customers manage their subscription (upgrade, downgrade,
        cancel, update payment method) without any custom UI on our side.

        Requires a Billing Portal configuration to be set up in the Stripe
        Dashboard (Settings → Billing → Customer portal).
        """
        portal_session = await stripe.billing_portal.Session.create_async(
            customer=stripe_customer_id,
            return_url=return_url,
        )
        logger.info(
            "Created Billing Portal Session | customer_id=%s",
            stripe_customer_id,
        )
        return portal_session

    # ── Subscription management ───────────────────────────────────────────────

    async def cancel_subscription(
        self, stripe_subscription_id: str
    ) -> "stripe.Subscription":
        """
        Schedule a subscription for cancellation at the end of the current
        billing period.

        We always cancel with `cancel_at_period_end=True` (not immediate) so
        users retain access until they've received the full value of the period
        they've paid for.  The actual downgrade happens when Stripe fires the
        `customer.subscription.deleted` webhook after the period ends.
        """
        subscription = await stripe.Subscription.modify_async(
            stripe_subscription_id,
            cancel_at_period_end=True,
        )
        logger.info(
            "Subscription scheduled for cancellation | subscription_id=%s",
            stripe_subscription_id,
        )
        return subscription

    async def retrieve_subscription(
        self, stripe_subscription_id: str
    ) -> "stripe.Subscription":
        return await stripe.Subscription.retrieve_async(stripe_subscription_id)

    # ── Webhook verification ──────────────────────────────────────────────────

    def construct_webhook_event(
        self, payload: bytes, signature: str
    ) -> "stripe.Event":
        """
        Verify the Stripe webhook signature and return the typed Event object.

        Raises `stripe.error.SignatureVerificationError` if the signature is
        invalid.  The webhook endpoint catches this and returns HTTP 400.

        The raw `payload` bytes MUST be passed here — never the parsed JSON.
        Stripe signs the raw body; re-serialising would break the signature.
        """
        return stripe.Webhook.construct_event(
            payload, signature, settings.STRIPE_WEBHOOK_SECRET
        )


# ── Module-level singletons ────────────────────────────────────────────────────

stripe_service = StripeService()


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _ts(unix_timestamp: Optional[int]) -> Optional[datetime]:
    """Convert a Unix timestamp (int) to a timezone-aware datetime, or None."""
    if unix_timestamp is None:
        return None
    return datetime.fromtimestamp(unix_timestamp, tz=timezone.utc)


def _get_price_id(stripe_sub: "stripe.Subscription") -> Optional[str]:
    """Extract the first Price ID from a Stripe Subscription object."""
    try:
        return stripe_sub["items"]["data"][0]["price"]["id"]
    except (KeyError, IndexError, TypeError):
        return None


def _price_to_plan(stripe_sub: "stripe.Subscription") -> str:
    """
    Map a Stripe Subscription to our internal plan name.

    Checks:
    1. `stripe_sub.metadata.plan` — set manually by us or via Stripe Dashboard
    2. The Price ID against settings.STRIPE_PRO_PRICE_ID / STRIPE_ENTERPRISE_PRICE_ID
    3. Falls back to "pro" (most common paid upgrade)
    """
    metadata_plan = (stripe_sub.get("metadata") or {}).get("plan", "")
    if metadata_plan in ("free", "pro", "enterprise"):
        return metadata_plan

    price_id = _get_price_id(stripe_sub)
    if price_id and price_id == settings.STRIPE_ENTERPRISE_PRICE_ID:
        return "enterprise"
    if price_id and price_id == settings.STRIPE_PRO_PRICE_ID:
        return "pro"

    # Unknown price → assume pro (safest default for a paid subscription)
    return "pro"
