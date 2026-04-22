import uuid
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Date, ForeignKey, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.models.company import Company


class Transaction(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "transactions"
    __table_args__ = (
        # Idempotent sync: prevent duplicate Codat transactions per tenant
        UniqueConstraint("company_id", "codat_transaction_id", name="uq_company_codat_txn"),
        # Dashboard queries always filter/sort on (company_id, date)
        Index("ix_transactions_company_date", "company_id", "date"),
        # Category breakdown queries
        Index("ix_transactions_company_category", "company_id", "category"),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
    )

    # ── Codat source identifiers ──────────────────────────────────────────────
    codat_transaction_id: Mapped[str] = mapped_column(String(255), nullable=False)
    codat_account_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # ── Financial fields ──────────────────────────────────────────────────────
    date: Mapped[date] = mapped_column(Date, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Decimal preserves precision; never use float for financial data.
    amount: Mapped[Decimal] = mapped_column(Numeric(precision=18, scale=4), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)

    # "debit" | "credit" | None
    transaction_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    account_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # "active" | "excluded" | "void"
    status: Mapped[str] = mapped_column(String(50), default="active", nullable=False)

    # ── Relationships ─────────────────────────────────────────────────────────
    company: Mapped["Company"] = relationship("Company", back_populates="transactions")

    def __repr__(self) -> str:
        return f"<Transaction id={self.id} date={self.date} amount={self.amount}>"
