"""
SyncLog model — audit trail for every Codat sync attempt.

Each row records one sync run for one connection:
  - who triggered it (manual API call, scheduled beat, or webhook)
  - how many transactions were fetched vs upserted
  - the full raw Codat API payload (JSONB) for debugging
  - the error message and traceback on failure

Querying patterns
-----------------
  latest sync per company  : filter company_id, order by started_at DESC, limit 1
  failed syncs today       : filter status="failed", started_at >= today
  slow syncs               : filter duration_seconds > threshold
"""
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.models.company import Company


class SyncLog(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "sync_logs"
    __table_args__ = (
        # Most queries filter by company and sort by time
        Index("ix_sync_logs_company_started", "company_id", "started_at"),
        # Monitor task ID → useful when correlating with Celery Flower
        Index("ix_sync_logs_task_id", "task_id"),
    )

    # ── Foreign keys ──────────────────────────────────────────────────────────
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Nullable: we may fail before resolving which connection caused the error
    codat_connection_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, index=True
    )

    # ── Task metadata ─────────────────────────────────────────────────────────
    # Celery task UUID — cross-reference with Flower / result backend
    task_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # "manual" | "scheduled" | "webhook"
    triggered_by: Mapped[str] = mapped_column(String(50), default="scheduled", nullable=False)

    # "started" | "success" | "partial" | "failed" | "skipped"
    status: Mapped[str] = mapped_column(String(50), default="started", nullable=False)

    # ── Sync statistics ───────────────────────────────────────────────────────
    transactions_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    transactions_upserted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # ── Timing ───────────────────────────────────────────────────────────────
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Stored separately so it can be queried/sorted without date arithmetic
    duration_seconds: Mapped[Optional[float]] = mapped_column(nullable=True)

    # ── Error info ────────────────────────────────────────────────────────────
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_traceback: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Raw Codat payload (JSONB for queryable debug data) ────────────────────
    # Stores the full list of raw transaction dicts returned by Codat.
    # JSONB enables Postgres operators like `raw_payload @> '[{"currency":"USD"}]'`
    # for ad-hoc debugging without needing to re-fetch from Codat.
    raw_payload: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)

    # ── Relationships ─────────────────────────────────────────────────────────
    company: Mapped["Company"] = relationship("Company", back_populates="sync_logs")

    def __repr__(self) -> str:
        return (
            f"<SyncLog id={self.id} "
            f"company_id={self.company_id} "
            f"status={self.status} "
            f"upserted={self.transactions_upserted}>"
        )
