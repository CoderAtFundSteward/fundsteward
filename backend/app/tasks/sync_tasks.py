"""
Celery tasks for syncing financial data from Codat.
"""
import asyncio
import logging
from uuid import UUID

from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.models.company import Company
from app.services.sync_service import SyncService
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


def _run_async(coro):
    """Execute an async coroutine inside a Celery (sync) worker."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@celery_app.task(name="app.tasks.sync_tasks.sync_company", bind=True, max_retries=3)
def sync_company(self, company_id: str) -> dict:
    """Trigger a full sync for a single company. Called manually or by beat."""
    async def _inner():
        async with AsyncSessionLocal() as db:
            service = SyncService(db)
            upserted = await service.sync_company(UUID(company_id))
            await db.commit()
            return upserted

    try:
        upserted = _run_async(_inner())
        logger.info("Sync complete for company %s — %d rows", company_id, upserted)
        return {"company_id": company_id, "upserted": upserted}
    except Exception as exc:
        logger.exception("Sync failed for company %s", company_id)
        raise self.retry(exc=exc, countdown=60)


@celery_app.task(name="app.tasks.sync_tasks.sync_all_companies")
def sync_all_companies() -> dict:
    """Scheduled beat task: enqueues a sync task for every company."""
    async def _get_company_ids():
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(Company.id))
            return [str(row[0]) for row in result.all()]

    company_ids = _run_async(_get_company_ids())
    for cid in company_ids:
        sync_company.delay(cid)

    logger.info("Enqueued sync for %d companies", len(company_ids))
    return {"enqueued": len(company_ids)}
