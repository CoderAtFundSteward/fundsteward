"""
Subscription model — tracks a company's billing plan and Stripe state.

Design
------
One row per company (enforced by UniqueConstraint on company_id).
Created automatically with plan="free" / status="free" when a company is
set up — no Stripe involvement for the free tier.

When a company upgrades, the row is updated in-place so queries are a
simple single-row lookup (no "latest subscription" aggregation needed).

Stripe identifiers (stripe_customer_id, stripe_subscription_id) are NULL
for the free plan and populated by the checkout webhook handler.

The Company model carries denormalised copies of stripe_customer_id,
stripe_subscription_id, and subscription_status for fast reads without
a join; those fields are kept in sync by the webhook handler.
"""
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.models.company import Company
    from app.models.user import User


class Subscription(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "subscriptions"
    __table_args__ = (
        # Enforce one subscription per company at the DB level
        UniqueConstraint("company_id", name="uq_subscription_company"),
        # Webhook look-ups: Stripe fires with customer/subscription IDs
        Index("ix_subscriptions_stripe_customer_id", "stripe_customer_id"),
        Index("ix_subscriptions_stripe_subscription_id", "stripe_subscription_id"),
    )

    # ── Tenant + initiating user ──────────────────────────────────────────────
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Tracks which user most recently initiated a plan change (audit trail)
    initiated_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # ── Plan ─────────────────────────────────────────────────────────────────
    # "free" | "pro" | "enterprise"
    plan: Mapped[str] = mapped_column(String(50), default="free", nullable=False)

    # ── Stripe identifiers — NULL for the free plan ───────────────────────────
    stripe_customer_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    stripe_subscription_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # The specific Stripe Price ID (links to a product/plan in Stripe's catalogue)
    stripe_price_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # ── Status ────────────────────────────────────────────────────────────────
    # "free" | "active" | "trialing" | "past_due" | "canceled" | "incomplete" | "unpaid"
    # Mirrors Stripe's subscription statuses; "free" is our own sentinel.
    status: Mapped[str] = mapped_column(String(50), default="free", nullable=False)

    # ── Billing cycle (NULL for free plan) ───────────────────────────────────
    current_period_start: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    current_period_end: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    trial_end: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # True when the user has cancelled but the subscription is still active
    # until current_period_end
    cancel_at_period_end: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    canceled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Relationships ─────────────────────────────────────────────────────────
    company: Mapped["Company"] = relationship("Company", back_populates="subscription")
    initiated_by: Mapped[Optional["User"]] = relationship("User")

    # ── Computed properties ───────────────────────────────────────────────────

    @property
    def is_active(self) -> bool:
        """True for any plan where the user has access to paid features."""
        return self.status in ("active", "trialing", "free")

    @property
    def is_paid(self) -> bool:
        """True only for paid plans that are currently active or trialing."""
        return self.plan != "free" and self.status in ("active", "trialing")

    @property
    def is_past_due(self) -> bool:
        return self.status == "past_due"

    def __repr__(self) -> str:
        return (
            f"<Subscription id={self.id} "
            f"company_id={self.company_id} "
            f"plan={self.plan} "
            f"status={self.status}>"
        )
