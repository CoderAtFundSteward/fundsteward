"""
Transaction Pydantic schemas.

Public response models
----------------------
TransactionResponse         – single transaction row
PaginatedTransactions       – paginated list with metadata
TransactionSummary          – aggregate totals for a filtered set
CategoryBreakdown           – per-category totals within a summary
SyncLogResponse             – one SyncLog audit row
PaginatedSyncLogs           – paginated sync history

Filter / query input
--------------------
TransactionFilters          – FastAPI `Depends`-injectable filter class.
                              Groups all query parameters so route handlers
                              stay concise and the filtering logic is
                              unit-testable in isolation.
"""
import math
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import List, Literal, Optional

from fastapi import Depends, Query
from pydantic import BaseModel, Field, computed_field, field_validator


# ─────────────────────────────────────────────────────────────────────────────
# Input: filter / pagination parameters
# ─────────────────────────────────────────────────────────────────────────────

class TransactionFilters:
    """
    Injectable query-parameter bundle for the transactions list endpoint.

    Usage in route handlers
    -----------------------
        @router.get("")
        async def list_transactions(
            filters: Annotated[TransactionFilters, Depends()],
            ...
        ): ...

    All parameters are optional.  When a parameter is `None` the
    corresponding filter clause is omitted from the SQL query.
    """

    def __init__(
        self,
        # ── Date range ────────────────────────────────────────────────────────
        date_from: Optional[date] = Query(
            default=None,
            description="Include only transactions on or after this date (YYYY-MM-DD)",
            example="2024-01-01",
        ),
        date_to: Optional[date] = Query(
            default=None,
            description="Include only transactions on or before this date (YYYY-MM-DD)",
            example="2024-12-31",
        ),
        # ── Category / type / account ─────────────────────────────────────────
        category: Optional[str] = Query(
            default=None,
            description="Exact category match (case-sensitive)",
            example="Expenses",
        ),
        transaction_type: Optional[Literal["debit", "credit"]] = Query(
            default=None,
            description="Filter by transaction direction",
        ),
        account_name: Optional[str] = Query(
            default=None,
            description="Exact account name match",
            example="Checking",
        ),
        status: Optional[Literal["active", "excluded", "void"]] = Query(
            default=None,
            description="Filter by transaction status",
        ),
        # ── Full-text search ──────────────────────────────────────────────────
        search: Optional[str] = Query(
            default=None,
            min_length=2,
            max_length=100,
            description="Case-insensitive substring search on description",
        ),
        # ── Amount range ──────────────────────────────────────────────────────
        amount_min: Optional[Decimal] = Query(
            default=None,
            description="Minimum transaction amount (inclusive)",
        ),
        amount_max: Optional[Decimal] = Query(
            default=None,
            description="Maximum transaction amount (inclusive)",
        ),
        # ── Sort ─────────────────────────────────────────────────────────────
        sort_by: Literal["date", "amount", "category", "description", "created_at"] = Query(
            default="date",
            description="Column to sort by",
        ),
        sort_order: Literal["asc", "desc"] = Query(
            default="desc",
            description="Sort direction",
        ),
        # ── Pagination ────────────────────────────────────────────────────────
        page: int = Query(default=1, ge=1, description="1-based page number"),
        page_size: int = Query(
            default=50,
            ge=1,
            le=200,
            description="Rows per page (max 200)",
        ),
    ) -> None:
        self.date_from = date_from
        self.date_to = date_to
        self.category = category
        self.transaction_type = transaction_type
        self.account_name = account_name
        self.status = status
        self.search = search
        self.amount_min = amount_min
        self.amount_max = amount_max
        self.sort_by = sort_by
        self.sort_order = sort_order
        self.page = page
        self.page_size = page_size

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    @property
    def has_any_filter(self) -> bool:
        return any([
            self.date_from, self.date_to, self.category,
            self.transaction_type, self.account_name, self.status,
            self.search, self.amount_min, self.amount_max,
        ])


# ─────────────────────────────────────────────────────────────────────────────
# Output: single transaction
# ─────────────────────────────────────────────────────────────────────────────

class TransactionResponse(BaseModel):
    """
    Full representation of one transaction row as returned by the API.

    `amount` is a `Decimal` to preserve financial precision — never `float`.
    The `amount_formatted` helper returns a human-readable string like
    "-$1,234.56" for display in the UI without needing a frontend formatter.
    """
    id: uuid.UUID
    codat_transaction_id: str
    codat_account_id: Optional[str] = None

    # Financial
    date: date
    description: Optional[str] = None
    amount: Decimal
    currency: str = "USD"
    transaction_type: Optional[str] = None
    category: Optional[str] = None
    account_name: Optional[str] = None
    status: str

    # Audit
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @computed_field  # type: ignore[misc]
    @property
    def is_debit(self) -> bool:
        return self.amount < 0 or self.transaction_type == "debit"

    @computed_field  # type: ignore[misc]
    @property
    def amount_formatted(self) -> str:
        symbol = "-" if self.amount < 0 else ""
        return f"{symbol}{self.currency} {abs(self.amount):,.2f}"


# ─────────────────────────────────────────────────────────────────────────────
# Output: paginated list
# ─────────────────────────────────────────────────────────────────────────────

class PaginationMeta(BaseModel):
    """Metadata block embedded in every paginated response."""
    total: int         = Field(description="Total matching records across all pages")
    page: int          = Field(description="Current page number (1-based)")
    page_size: int     = Field(description="Rows returned per page")
    pages: int         = Field(description="Total number of pages")
    has_next: bool     = Field(description="Whether a next page exists")
    has_previous: bool = Field(description="Whether a previous page exists")

    @classmethod
    def build(cls, total: int, page: int, page_size: int) -> "PaginationMeta":
        pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        return cls(
            total=total,
            page=page,
            page_size=page_size,
            pages=pages,
            has_next=page < pages,
            has_previous=page > 1,
        )


class PaginatedTransactions(BaseModel):
    items: List[TransactionResponse]
    meta: PaginationMeta

    # Convenience pass-throughs so existing callers keep working
    @property
    def total(self) -> int:
        return self.meta.total

    @property
    def pages(self) -> int:
        return self.meta.pages


# ─────────────────────────────────────────────────────────────────────────────
# Output: aggregate summary
# ─────────────────────────────────────────────────────────────────────────────

class CategoryBreakdown(BaseModel):
    """Totals for one category within a summary."""
    category: Optional[str] = Field(description="Category name; None = uncategorised")
    transaction_count: int
    total_amount: Decimal
    total_inflow: Decimal  = Decimal("0")
    total_outflow: Decimal = Decimal("0")


class TransactionSummary(BaseModel):
    """
    Aggregate statistics for the transactions matching the current filters.

    Returned by `GET /transactions/summary`.  The frontend uses this for the
    KPI cards on the dashboard without needing to download all transaction rows.
    """
    # Overall totals
    transaction_count: int
    total_inflow: Decimal   = Field(description="Sum of all positive amounts")
    total_outflow: Decimal  = Field(description="Sum of all negative amounts (absolute value)")
    net_amount: Decimal     = Field(description="total_inflow - total_outflow")
    currency: str           = "USD"

    # Date range of the matched transactions
    earliest_date: Optional[date] = None
    latest_date: Optional[date]   = None

    # Category-level breakdown (sorted by |total_amount| desc)
    by_category: List[CategoryBreakdown] = Field(default_factory=list)


# ─────────────────────────────────────────────────────────────────────────────
# Output: sync history
# ─────────────────────────────────────────────────────────────────────────────

class SyncLogResponse(BaseModel):
    """One SyncLog audit row as returned by GET /transactions/sync-history."""
    id: uuid.UUID
    status: str
    triggered_by: str
    codat_connection_id: Optional[str] = None
    task_id: Optional[str] = None
    transactions_fetched: int
    transactions_upserted: int
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    error_message: Optional[str] = None

    model_config = {"from_attributes": True}


class PaginatedSyncLogs(BaseModel):
    items: List[SyncLogResponse]
    meta: PaginationMeta
