import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.models.company import Company


class CodatConnection(Base, UUIDMixin, TimestampMixin):
    """Tracks a Codat company + data-connection for a single tenant.

    One tenant can theoretically have multiple connections (e.g. QuickBooks
    *and* Xero), so the table is one-to-many from Company.
    """

    __tablename__ = "codat_connections"
    __table_args__ = (
        # Fast look-up when the webhook fires with a Codat company ID
        Index("ix_codat_connections_codat_company_id", "codat_company_id", unique=True),
        # List all connections for a tenant
        Index("ix_codat_connections_company_id", "company_id"),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
    )

    # ── Codat identifiers ─────────────────────────────────────────────────────
    # The Codat *company* resource (created once per tenant)
    codat_company_id: Mapped[str] = mapped_column(String(255), nullable=False)
    # The Codat *connection* resource (created when the user links an integration)
    codat_connection_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # Short platform key Codat uses: "qbo" = QuickBooks, "xero" = Xero, etc.
    platform_key: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    platform_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    # ── Status ────────────────────────────────────────────────────────────────
    # Mirrors Codat's DataConnectionStatus: "pending" | "linked" | "deauthorized" | "unlinked"
    status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False)

    # ── Sync tracking ─────────────────────────────────────────────────────────
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Relationships ─────────────────────────────────────────────────────────
    company: Mapped["Company"] = relationship("Company", back_populates="codat_connections")

    @property
    def is_linked(self) -> bool:
        return self.status == "linked" and self.codat_connection_id is not None

    def __repr__(self) -> str:
        return (
            f"<CodatConnection id={self.id} "
            f"company_id={self.company_id} "
            f"status={self.status}>"
        )
