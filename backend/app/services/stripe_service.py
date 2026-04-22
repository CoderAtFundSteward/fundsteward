"""
Stripe service — wraps the Stripe Python SDK for FundSteward's billing flows.

Responsibilities
----------------
`StripeService`  — async Stripe API calls (Checkout, Billing Portal,
                   subscription management, webhook verification).
                   Uses stripe-python ≥ 7.0 native async methods.

Database operations on the Subscription model live in
`subscription_service.py` to keep concerns separate and make both
layers unit-testable independently.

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

import stripe

from app.core.config import settings
from app.models.company import Company
from app.models.user import User

logger = logging.getLogger(__name__)

# Configure Stripe once at module load.
# The secret key is only ever read server-side — never exposed to clients.
stripe.api_key = settings.STRIPE_SECRET_KEY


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
        sub_service: "SubscriptionService",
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

    Resolution order
    ----------------
    1. `stripe_sub.metadata.plan` — explicit override set by us or via the
       Stripe Dashboard (useful for grandfathered plans).
    2. Price ID matched against STRIPE_PRO_PRICE_ID / STRIPE_ENTERPRISE_PRICE_ID
       from settings.
    3. Raises `ValueError` for unrecognised price IDs so misconfiguration is
       immediately visible in logs rather than silently granting paid access.
    """
    metadata_plan = (stripe_sub.get("metadata") or {}).get("plan", "")
    if metadata_plan in ("free", "pro", "enterprise"):
        return metadata_plan

    price_id = _get_price_id(stripe_sub)
    if price_id and settings.STRIPE_ENTERPRISE_PRICE_ID and price_id == settings.STRIPE_ENTERPRISE_PRICE_ID:
        return "enterprise"
    if price_id and settings.STRIPE_PRO_PRICE_ID and price_id == settings.STRIPE_PRO_PRICE_ID:
        return "pro"

    raise ValueError(
        f"Unrecognised Stripe Price ID '{price_id}' on subscription '{stripe_sub.id}'. "
        "Set STRIPE_PRO_PRICE_ID / STRIPE_ENTERPRISE_PRICE_ID in your environment, "
        "or add a 'plan' key to the Stripe subscription metadata."
    )
