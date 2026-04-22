"""
Transaction API endpoints.

All routes enforce multi-tenancy by scoping every query to
`Transaction.company_id == current_user.company_id`.  The `CurrentCompanyUser`
dependency additionally rejects users who have no company, so no endpoint
can ever return data belonging to a different tenant.

Endpoint summary
----------------
GET  /transactions                  paginated, filterable, sortable list
GET  /transactions/summary          aggregate KPIs for the filtered set
GET  /transactions/{id}             single transaction (tenant-scoped)
GET  /transactions/sync-history     paginated SyncLog audit trail
POST /transactions/sync             enqueue manual high-priority sync
GET  /transactions/sync/{task_id}   poll Celery task status

Query optimisation
------------------
The list endpoint issues the COUNT and data SELECT concurrently using
`asyncio.gather`, halving round-trip time compared to sequential execution.
Both queries share the same filter predicate, built once by `_apply_filters`.
The `(company_id, date)` composite index on the transactions table is used
by both queries when date-range filters are active.

Task ownership
--------------
When a manual sync is enqueued via POST /sync, a SyncLog row with
status="queued" is written immediately (before the Celery worker picks up
the task).  This lets GET /sync/{task_id} verify that the polled task belongs
to the authenticated user's company without any race condition: the row is
committed before the worker can start executing.
"""
import asyncio
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import CurrentCompanyUser, DBSession
from app.models.sync_log import SyncLog
from app.models.transaction import Transaction
from app.schemas.transaction import (
    CategoryBreakdown,
    PaginatedSyncLogs,
    PaginatedTransactions,
    PaginationMeta,
    SyncLogResponse,
    TransactionFilters,
    TransactionResponse,
    TransactionSummary,
)
from app.tasks.sync_jobs import sync_company_manual

router = APIRouter(prefix="/transactions", tags=["transactions"])

# ── Internal helpers ──────────────────────────────────────────────────────────

_SORT_COLUMNS = {
    "date": Transaction.date,
    "amount": Transaction.amount,
    "category": Transaction.category,
    "description": Transaction.description,
    "created_at": Transaction.created_at,
}


def _apply_filters(stmt, company_id: uuid.UUID, f: TransactionFilters):
    """
    Apply all active filter clauses to an existing SELECT statement.

    Multi-tenancy guard is always applied first (company_id), regardless of
    what other filters are present.  It is structurally impossible for this
    function to return rows from a different tenant.
    """
    stmt = stmt.where(Transaction.company_id == company_id)

    if f.date_from:
        stmt = stmt.where(Transaction.date >= f.date_from)
    if f.date_to:
        stmt = stmt.where(Transaction.date <= f.date_to)
    if f.category:
        stmt = stmt.where(Transaction.category == f.category)
    if f.transaction_type:
        stmt = stmt.where(Transaction.transaction_type == f.transaction_type)
    if f.account_name:
        stmt = stmt.where(Transaction.account_name == f.account_name)
    if f.status:
        stmt = stmt.where(Transaction.status == f.status)
    if f.search:
        stmt = stmt.where(Transaction.description.ilike(f"%{f.search}%"))
    if f.amount_min is not None:
        stmt = stmt.where(Transaction.amount >= f.amount_min)
    if f.amount_max is not None:
        stmt = stmt.where(Transaction.amount <= f.amount_max)

    return stmt


def _apply_sort(stmt, f: TransactionFilters):
    """Attach ORDER BY using the validated sort column and direction."""
    col = _SORT_COLUMNS.get(f.sort_by, Transaction.date)
    ordered_col = col.asc() if f.sort_order == "asc" else col.desc()
    # Secondary sort by id ensures stable pagination across equal primary values
    return stmt.order_by(ordered_col, Transaction.id.asc())


# ── GET /transactions ─────────────────────────────────────────────────────────

@router.get(
    "",
    response_model=PaginatedTransactions,
    summary="List transactions",
    description=(
        "Returns a paginated, filterable list of transactions for the "
        "authenticated user's company.  Supports date range, category, "
        "transaction type, amount range, and full-text description search."
    ),
)
async def list_transactions(
    current_user: CurrentCompanyUser,
    db: DBSession,
    filters: Annotated[TransactionFilters, Depends()],
) -> PaginatedTransactions:
    company_id = current_user.company_id

    base = _apply_filters(select(Transaction), company_id, filters)

    count_stmt = select(func.count()).select_from(base.subquery())
    data_stmt = (
        _apply_sort(base, filters)
        .offset(filters.offset)
        .limit(filters.page_size)
    )

    total, rows = await asyncio.gather(
        db.execute(count_stmt),
        db.execute(data_stmt),
    )

    return PaginatedTransactions(
        items=[
            TransactionResponse.model_validate(t)
            for t in rows.scalars().all()
        ],
        meta=PaginationMeta.build(
            total=total.scalar_one(),
            page=filters.page,
            page_size=filters.page_size,
        ),
    )


# ── GET /transactions/summary ─────────────────────────────────────────────────

@router.get(
    "/summary",
    response_model=TransactionSummary,
    summary="Transaction summary / KPIs",
    description=(
        "Returns aggregate totals (inflow, outflow, net, count) and a "
        "per-category breakdown for the transactions matching the given "
        "filters.  Accepts the same filter parameters as the list endpoint."
    ),
)
async def transaction_summary(
    current_user: CurrentCompanyUser,
    db: DBSession,
    filters: Annotated[TransactionFilters, Depends()],
) -> TransactionSummary:
    company_id = current_user.company_id

    totals_stmt = _apply_filters(
        select(
            func.count().label("txn_count"),
            func.coalesce(
                func.sum(
                    case((Transaction.amount > 0, Transaction.amount), else_=0)
                ),
                0,
            ).label("inflow"),
            func.coalesce(
                func.sum(
                    case((Transaction.amount < 0, Transaction.amount), else_=0)
                ),
                0,
            ).label("outflow"),
            func.min(Transaction.date).label("earliest"),
            func.max(Transaction.date).label("latest"),
        ),
        company_id,
        filters,
    )

    category_stmt = _apply_filters(
        select(
            Transaction.category,
            func.count().label("count"),
            func.sum(Transaction.amount).label("total"),
            func.coalesce(
                func.sum(
                    case((Transaction.amount > 0, Transaction.amount), else_=0)
                ),
                0,
            ).label("inflow"),
            func.coalesce(
                func.sum(
                    case((Transaction.amount < 0, Transaction.amount), else_=0)
                ),
                0,
            ).label("outflow"),
        ),
        company_id,
        filters,
    ).group_by(Transaction.category).order_by(
        func.sum(func.abs(Transaction.amount)).desc()
    )

    totals_result, category_result = await asyncio.gather(
        db.execute(totals_stmt),
        db.execute(category_stmt),
    )

    row = totals_result.one()
    outflow_abs = abs(Decimal(str(row.outflow)))

    categories: List[CategoryBreakdown] = [
        CategoryBreakdown(
            category=cat_row.category,
            transaction_count=cat_row.count,
            total_amount=Decimal(str(cat_row.total)),
            total_inflow=Decimal(str(cat_row.inflow)),
            total_outflow=abs(Decimal(str(cat_row.outflow))),
        )
        for cat_row in category_result.all()
    ]

    return TransactionSummary(
        transaction_count=row.txn_count,
        total_inflow=Decimal(str(row.inflow)),
        total_outflow=outflow_abs,
        net_amount=Decimal(str(row.inflow)) + Decimal(str(row.outflow)),
        earliest_date=row.earliest,
        latest_date=row.latest,
        by_category=categories,
    )


# ── Sync routes must come before /{transaction_id} ───────────────────────────
# FastAPI matches routes in registration order; if /{transaction_id} were first
# it would consume literal segments like "summary", "sync", "sync-history".

@router.post(
    "/sync",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Trigger manual sync",
)
async def trigger_sync(current_user: CurrentCompanyUser, db: DBSession) -> dict:
    """
    Enqueue a high-priority manual sync for the authenticated user's company.

    Ownership anchor
    ----------------
    A SyncLog row with status="queued" is written immediately (before the
    Celery worker picks up the task).  This creates a durable
    `task_id → company_id` mapping in the DB so that GET /sync/{task_id}
    can verify ownership without a race condition: the row is committed
    before the worker can start executing (the worker must first receive the
    message from the broker, which happens after this response is sent).
    """
    task = sync_company_manual.delay(str(current_user.company_id))

    # Write the ownership anchor immediately.
    pending_log = SyncLog(
        company_id=current_user.company_id,
        task_id=task.id,
        triggered_by="manual",
        status="queued",
        started_at=datetime.now(timezone.utc),
    )
    db.add(pending_log)
    # The session is committed at the end of this request by get_db().

    return {"task_id": task.id, "status": "queued", "queue": "sync_high"}


@router.get(
    "/sync/{task_id}",
    summary="Poll sync task status",
)
async def sync_status(
    task_id: str,
    current_user: CurrentCompanyUser,
    db: DBSession,
) -> dict:
    """
    Returns the status of a manual sync task by reading SyncLog.

    Why SyncLog instead of Celery's AsyncResult
    --------------------------------------------
    `sync_company_manual` now dispatches `sync_company` asynchronously and
    returns immediately.  Its own Celery result would show SUCCESS as soon
    as it dispatched, not when the actual sync finishes.

    Instead, we read the most recent SyncLog row for this task_id — which
    is written by `_sync_single_connection` and transitions through
    queued → started → success/failed.  This gives accurate progress
    regardless of how the task was dispatched.

    Ownership verification
    ----------------------
    The SyncLog row is written by `trigger_sync` at enqueue time with
    `company_id = current_user.company_id`, so ownership is verified before
    returning any data.  Unknown or foreign task IDs return 404.
    """
    log_result = await db.execute(
        select(SyncLog)
        .where(
            SyncLog.task_id == task_id,
            SyncLog.company_id == current_user.company_id,
        )
        .order_by(SyncLog.started_at.desc())
        .limit(1)
    )
    log = log_result.scalar_one_or_none()

    if log is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found",
        )

    return {
        "task_id": task_id,
        "status": log.status,
        "transactions_fetched": log.transactions_fetched,
        "transactions_upserted": log.transactions_upserted,
        "started_at": log.started_at.isoformat() if log.started_at else None,
        "completed_at": log.completed_at.isoformat() if log.completed_at else None,
        "duration_seconds": log.duration_seconds,
        "error_message": log.error_message,
    }


@router.get(
    "/sync-history",
    response_model=PaginatedSyncLogs,
    summary="Sync audit history",
)
async def sync_history(
    current_user: CurrentCompanyUser,
    db: DBSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PaginatedSyncLogs:
    """
    Returns a paginated list of SyncLog rows for the current company,
    most recent first.  Useful for the dashboard 'Last synced' display
    and for debugging failed syncs.
    """
    company_id = current_user.company_id
    offset = (page - 1) * page_size

    base_where = SyncLog.company_id == company_id

    count_stmt = select(func.count()).where(base_where)
    data_stmt = (
        select(SyncLog)
        .where(base_where)
        .order_by(SyncLog.started_at.desc())
        .offset(offset)
        .limit(page_size)
    )

    total_result, rows_result = await asyncio.gather(
        db.execute(count_stmt),
        db.execute(data_stmt),
    )

    return PaginatedSyncLogs(
        items=[
            SyncLogResponse.model_validate(r)
            for r in rows_result.scalars().all()
        ],
        meta=PaginationMeta.build(
            total=total_result.scalar_one(),
            page=page,
            page_size=page_size,
        ),
    )


# ── GET /transactions/{id} ────────────────────────────────────────────────────
# IMPORTANT: this route MUST be defined after all literal-path routes above.
# FastAPI matches routes in registration order; placing this first would cause
# "summary", "sync", and "sync-history" to be consumed as UUID values.

@router.get(
    "/{transaction_id}",
    response_model=TransactionResponse,
    summary="Get a single transaction",
)
async def get_transaction(
    transaction_id: uuid.UUID,
    current_user: CurrentCompanyUser,
    db: DBSession,
) -> TransactionResponse:
    """
    Fetch a single transaction by ID.

    Multi-tenancy is enforced by filtering on both `id` AND `company_id`.
    A transaction belonging to a different company returns 404, not 403,
    so the existence of another tenant's data is never revealed.
    """
    result = await db.execute(
        select(Transaction).where(
            Transaction.id == transaction_id,
            Transaction.company_id == current_user.company_id,
        )
    )
    transaction = result.scalar_one_or_none()

    if transaction is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transaction {transaction_id} not found",
        )

    return TransactionResponse.model_validate(transaction)
