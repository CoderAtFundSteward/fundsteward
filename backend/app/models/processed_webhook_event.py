"""
ProcessedWebhookEvent — idempotency guard for Stripe webhook events.

Stripe may deliver the same event more than once (retries on network timeouts,
duplicate deliveries from different Stripe regions, etc.).  Before processing
any webhook event we insert a row here; the unique constraint on `event_id`
causes the INSERT to fail if the event was already handled, which we use as
an early-return signal.

The row is inserted atomically within the same database transaction as the
subscription update, so there is no window where an event could be processed
twice: either both the guard row and the subscription update commit, or neither
does.
"""
from datetime import datetime, timezone

from sqlalchemy import DateTime, Index, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDMixin


class ProcessedWebhookEvent(Base, UUIDMixin):
    __tablename__ = "processed_webhook_events"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_processed_webhook_event_id"),
        Index("ix_processed_webhook_events_event_id", "event_id"),
    )

    event_id: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(String(255), nullable=False)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
