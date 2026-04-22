"""
Transaction endpoints.

All endpoints require the user to belong to a company (`CurrentCompanyUser`),
which replaces the manual `if not current_user.company_id` guard used previously.
"""
import math
from typing import Optional

from fastapi import APIRouter, Query, status
from sqlalchemy import func, select

from app.core.dependencies import CurrentCompanyUser, DBSession
from app.models.transaction import Transaction
from app.schemas.transaction import PaginatedTransactions, TransactionResponse
from app.tasks.sync_tasks import sync_company

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.get("", response_model=PaginatedTransactions)
async def list_transactions(
    current_user: CurrentCompanyUser,
    db: DBSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    category: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
) -> PaginatedTransactions:
    base = select(Transaction).where(Transaction.company_id == current_user.company_id)

    if category:
        base = base.where(Transaction.category == category)
    if search:
        base = base.where(Transaction.description.ilike(f"%{search}%"))

    total: int = (
        await db.execute(select(func.count()).select_from(base.subquery()))
    ).scalar_one()

    rows = (
        await db.execute(
            base.order_by(Transaction.date.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    return PaginatedTransactions(
        items=[TransactionResponse.model_validate(t) for t in rows],
        total=total,
        page=page,
        page_size=page_size,
        pages=max(1, math.ceil(total / page_size)),
    )


@router.post("/sync", status_code=status.HTTP_202_ACCEPTED)
async def trigger_sync(current_user: CurrentCompanyUser) -> dict:
    """Enqueue a Celery sync task for the authenticated user's company."""
    task = sync_company.delay(str(current_user.company_id))
    return {"task_id": task.id, "status": "queued"}


@router.get("/sync/{task_id}")
async def sync_status(task_id: str, current_user: CurrentCompanyUser) -> dict:
    """Poll the status of a previously queued sync task."""
    from app.tasks.celery_app import celery_app

    result = celery_app.AsyncResult(task_id)
    return {
        "task_id": task_id,
        "status": result.status,
        "result": result.result if result.ready() else None,
    }
