import uuid
from datetime import datetime

from sqlalchemy import DateTime, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, MappedColumn, declared_attr, mapped_column


class Base(DeclarativeBase):
    """
    Project-wide declarative base.

    All ORM models inherit from this. The `declared_attr` mixins below
    attach columns via the descriptor protocol so that SQLAlchemy 2 handles
    multi-table inheritance and `__table_args__` correctly.
    """


class UUIDMixin:
    """Primary-key mixin.  Uses Python-side uuid4 so the value is known
    before the INSERT, which simplifies unit tests and avoids an extra
    SELECT after flush."""

    @declared_attr
    def id(cls) -> MappedColumn[uuid.UUID]:  # noqa: N805
        return mapped_column(
            UUID(as_uuid=True),
            primary_key=True,
            default=uuid.uuid4,
            # server_default keeps the column consistent when rows are
            # inserted via raw SQL (e.g. bulk-copy migrations).
            server_default=text("gen_random_uuid()"),
        )


class TimestampMixin:
    """Automatic created_at / updated_at columns.

    `updated_at` uses *both* a Python-side `onupdate` callable (fires on
    ORM UPDATE statements) **and** a PostgreSQL expression default so
    raw-SQL updates are also reflected correctly.
    """

    @declared_attr
    def created_at(cls) -> MappedColumn[datetime]:  # noqa: N805
        return mapped_column(
            DateTime(timezone=True),
            nullable=False,
            server_default=func.now(),
        )

    @declared_attr
    def updated_at(cls) -> MappedColumn[datetime]:  # noqa: N805
        return mapped_column(
            DateTime(timezone=True),
            nullable=False,
            server_default=func.now(),
            # Python-side hook: fires whenever SQLAlchemy emits an UPDATE
            onupdate=func.now(),
        )
