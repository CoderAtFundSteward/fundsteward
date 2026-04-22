"""
SubscriptionService — database operations for the Subscription model.

This is the single point of truth for reading and writing subscription state.
It has no dependency on the Stripe SDK; all Stripe API calls live in
`stripe_service.py`.  Keeping them separate makes unit-testing the DB logic
straightforward without mocking the Stripe HTTP client.

All mutating methods call `flush()` rather than `commit()` so they stay
within the caller's unit-of-work.  The session is committed by FastAPI's
`get_db` dependency at the end of the request, or by the Celery task on
success.
"""
import logging
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

import stripe
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import SubscriptionPlan, SubscriptionStatus
from app.models.company import Company
from app.models.subscription import Subscription

logger = logging.getLogger(__name__)


class SubscriptionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ── Reads ─────────────────────────────────────────────────────────────────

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

        Safe to call multiple times — idempotent by design.
        """
        sub = await self.get_for_company(company_id)
        if sub:
            return sub

        sub = Subscription(
            company_id=company_id,
            initiated_by_user_id=user_id,
            plan=SubscriptionPlan.FREE,
            status=SubscriptionStatus.FREE,
        )
        self.db.add(sub)
        await self.db.flush()
        logger.info("Created free subscription | company_id=%s", company_id)
        return sub

    # ── Writes ────────────────────────────────────────────────────────────────

    async def set_stripe_customer_id(
        self,
        company: Company,
        stripe_customer_id: str,
    ) -> None:
        """
        Persist the Stripe Customer ID on both the Subscription row and the
        denormalised Company field.
        """
        sub = await self.get_or_create_free(company.id)
        sub.stripe_customer_id = stripe_customer_id
        self.db.add(sub)

        company.stripe_customer_id = stripe_customer_id
        self.db.add(company)

        await self.db.flush()

    async def apply_stripe_subscription(
        self,
        company: Company,
        stripe_sub: "stripe.Subscription",
    ) -> Subscription:
        """
        Upsert the Subscription row and denormalised Company fields from a
        live Stripe Subscription object.

        Called by both the checkout webhook and subscription-updated webhook.
        """
        # Imported here to avoid a circular dependency at module load time
        from app.services.stripe_service import _price_to_plan, _get_price_id, _ts

        sub = await self.get_or_create_free(company.id)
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
        Reset the company to the free plan.

        Called by the `customer.subscription.deleted` webhook handler —
        does NOT make any Stripe API call.
        """
        sub = await self.get_or_create_free(company.id)

        sub.plan = SubscriptionPlan.FREE
        sub.status = SubscriptionStatus.FREE
        sub.stripe_subscription_id = None
        sub.stripe_price_id = None
        sub.current_period_start = None
        sub.current_period_end = None
        sub.cancel_at_period_end = False
        sub.canceled_at = datetime.now(timezone.utc)
        sub.trial_end = None

        self.db.add(sub)

        company.stripe_subscription_id = None
        company.subscription_status = SubscriptionStatus.FREE
        self.db.add(company)

        await self.db.flush()
        logger.info("Downgraded to free | company_id=%s", company.id)
        return sub
