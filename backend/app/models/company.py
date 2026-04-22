from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.models.connection import CodatConnection
    from app.models.subscription import Subscription
    from app.models.sync_log import SyncLog
    from app.models.transaction import Transaction
    from app.models.user import User


class Company(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "companies"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Stripe placeholders (future-ready)
    stripe_customer_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    stripe_subscription_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    subscription_status: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    users: Mapped[List["User"]] = relationship("User", back_populates="company")
    codat_connections: Mapped[List["CodatConnection"]] = relationship(
        "CodatConnection", back_populates="company", cascade="all, delete-orphan"
    )
    transactions: Mapped[List["Transaction"]] = relationship(
        "Transaction", back_populates="company", cascade="all, delete-orphan"
    )
    sync_logs: Mapped[List["SyncLog"]] = relationship(
        "SyncLog", back_populates="company", cascade="all, delete-orphan"
    )
    # One subscription per company (created automatically as "free" on company setup)
    subscription: Mapped[Optional["Subscription"]] = relationship(
        "Subscription",
        back_populates="company",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Company id={self.id} name={self.name}>"
