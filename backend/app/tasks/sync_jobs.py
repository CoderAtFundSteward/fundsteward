"""
sync_jobs.py — Primary Celery tasks for background financial data sync.

Task hierarchy
--------------

  sync_all_companies          (beat, every N minutes)
        │
        └── sync_company      (one per company, parallel via Celery group)
              │
              └── _sync_single_connection   (one per linked connection)

Each sync run writes a SyncLog row that records:
  - Who triggered it (manual / scheduled / webhook)
  - How many transactions were fetched vs upserted
  - The full raw Codat JSON payload for debugging
  - Duration, error message, and traceback on failure

Retry strategy
--------------
  Attempt 1  → immediate
  Attempt 2  → 60 s backoff
  Attempt 3  → 120 s backoff
  Attempt 4  → 240 s backoff (max_retries=3, so this is the final attempt)

  CodatRateLimitError  → retried after Retry-After header seconds
  CodatDataNotReady    → retried after 30 s (dataset still building on Codat)
  CodatAuthError       → NOT retried (bad API key — human intervention needed)
  Other CodatAPIError  → retried up to max_retries

Scalability design
------------------
  - `sync_all_companies` uses `celery.group` to dispatch all company syncs
    in parallel rather than sequentially. Workers pull tasks from the queue
    at their own concurrency level, so 100 companies sync concurrently
    (bounded by worker concurrency settings).
  - Manual syncs are routed to the `sync_high` queue so they run ahead of
    the background `sync` queue without needing separate worker processes in
    development (both queues are processed by the same worker).
  - The per-task rate limit (CELERY_SYNC_RATE_LIMIT, default 20/m) ensures
    we stay within Codat's API limits even under heavy load.
  - `worker_prefetch_multiplier=1` (set in celery_app.py) ensures each
    worker child handles one task at a time, so slow Codat API responses on
    one company don't block others.
"""
import logging
import traceback
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional
from uuid import UUID

from celery import group
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.enums import ConnectionStatus, SyncStatus, SyncTrigger
from app.core.exceptions import (
    CodatAPIError,
    CodatAuthError,
    CodatDataNotReady,
    CodatRateLimitError,
)
from app.core.plans import get_plan
from app.models.company import Company
from app.models.connection import CodatConnection
from app.models.subscription import Subscription
from app.models.sync_log import SyncLog
from app.models.transaction import Transaction
from app.services.codat_client_sync import SyncCodatClient
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

# ── Synchronous database engine (psycopg2) ────────────────────────────────────
# Celery workers are synchronous.  We derive the sync URL from the async one.

_sync_url = (
    settings.DATABASE_URL
    .replace("postgresql+asyncpg://", "postgresql+psycopg2://")
    .replace("postgresql+asyncio://", "postgresql+psycopg2://")
)

_sync_engine = create_engine(
    _sync_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    pool_recycle=1800,
)
_SyncSession = sessionmaker(bind=_sync_engine, autoflush=False, autocommit=False)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_decimal(value: Any, fallback: Decimal = Decimal("0")) -> Decimal:
    """Convert any value to Decimal without raising; logs on failure."""
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return fallback


def _map_transaction_row(company_id: UUID, raw) -> dict:
    """
    Map a `_CodatTransaction` object to a dict suitable for bulk INSERT.

    The `raw` object is the typed Pydantic model from `schemas/connection.py`.
    """
    return {
        "company_id": company_id,
        "codat_transaction_id": raw.id,
        "codat_account_id": raw.account_id or None,
        "date": raw.date[:10] if raw.date else "1970-01-01",
        "description": raw.description,
        "amount": _safe_decimal(raw.amount),
        "currency": raw.currency or "USD",
        "transaction_type": raw.transaction_type,
        "category": raw.category,
        "account_name": raw.account_name,
        "status": "active",
    }


def _retry_countdown(attempt: int) -> int:
    """Exponential backoff: 60s → 120s → 240s."""
    return 60 * (2 ** (attempt - 1))


# ── Core sync logic ───────────────────────────────────────────────────────────

def _sync_single_connection(
    db: Session,
    codat: SyncCodatClient,
    company_id: UUID,
    conn: CodatConnection,
    task_id: str,
    triggered_by: str,
) -> SyncLog:
    """
    Sync one Codat connection.

    Writes a SyncLog row (started → success/failed) and upserts transactions.
    Returns the SyncLog row so the caller can aggregate stats.
    """
    started = _now()

    log = SyncLog(
        company_id=company_id,
        codat_connection_id=conn.codat_connection_id,
        task_id=task_id,
        triggered_by=triggered_by,
        status=SyncStatus.STARTED,
        started_at=started,
    )
    db.add(log)
    db.flush()  # get the log.id without committing

    logger.info(
        "Sync started | sync_log_id=%s | codat_connection_id=%s | company_id=%s",
        log.id,
        conn.codat_connection_id,
        company_id,
    )

    try:
        raw_txns = codat.fetch_all_transactions(
            conn.codat_company_id,
            conn.codat_connection_id,
        )
    except CodatDataNotReady:
        logger.warning(
            "Codat dataset not ready | codat_connection_id=%s | will retry",
            conn.codat_connection_id,
        )
        _finalize_log(
            db, log, status=SyncStatus.SKIPPED,
            error_message="Codat dataset not ready — queued for retry",
            started=started,
        )
        raise  # let the task-level handler retry

    except Exception as exc:
        _finalize_log(
            db, log, status=SyncStatus.FAILED,
            error_message=str(exc),
            error_traceback=traceback.format_exc(),
            started=started,
        )
        raise

    fetched = len(raw_txns)
    log.transactions_fetched = fetched

    # Persist the raw Codat payload for debugging.
    # We store a dict keyed by codat_transaction_id so individual records can
    # be looked up with a Postgres JSONB path expression.
    log.raw_payload = {
        "connection_id": conn.codat_connection_id,
        "codat_company_id": conn.codat_company_id,
        "fetched_at": started.isoformat(),
        "transactions": [t.model_dump(by_alias=True) for t in raw_txns],
    }

    if not raw_txns:
        _finalize_log(db, log, status=SyncStatus.SUCCESS, started=started)
        logger.info(
            "No transactions to sync | codat_connection_id=%s",
            conn.codat_connection_id,
        )
        return log

    rows = [_map_transaction_row(company_id, t) for t in raw_txns]

    stmt = (
        insert(Transaction)
        .values(rows)
        .on_conflict_do_update(
            constraint="uq_company_codat_txn",
            set_={
                "description": insert(Transaction).excluded.description,
                "amount": insert(Transaction).excluded.amount,
                "currency": insert(Transaction).excluded.currency,
                "status": insert(Transaction).excluded.status,
                "category": insert(Transaction).excluded.category,
                "account_name": insert(Transaction).excluded.account_name,
                "transaction_type": insert(Transaction).excluded.transaction_type,
            },
        )
    )

    result = db.execute(stmt)
    upserted = result.rowcount
    log.transactions_upserted = upserted

    # Update the connection's last_synced_at timestamp
    conn.last_synced_at = _now()
    db.add(conn)

    _finalize_log(db, log, status=SyncStatus.SUCCESS, started=started)
    logger.info(
        "Sync success | sync_log_id=%s | fetched=%d | upserted=%d | codat_connection_id=%s",
        log.id,
        fetched,
        upserted,
        conn.codat_connection_id,
    )
    return log


def _finalize_log(
    db: Session,
    log: SyncLog,
    status: str,
    started: datetime,
    error_message: Optional[str] = None,
    error_traceback: Optional[str] = None,
) -> None:
    """Stamp the SyncLog row with a final status and duration."""
    completed = _now()
    log.status = status
    log.completed_at = completed
    log.duration_seconds = (completed - started).total_seconds()
    if error_message:
        log.error_message = error_message
    if error_traceback:
        log.error_traceback = error_traceback
    db.add(log)


# ── Celery tasks ──────────────────────────────────────────────────────────────

@celery_app.task(
    name="app.tasks.sync_jobs.sync_company",
    bind=True,
    max_retries=3,
    # Rate-limit: prevents stampede against Codat's API
    rate_limit=settings.CELERY_SYNC_RATE_LIMIT,
    # Queue set in celery_app.py routing rules
    queue="sync",
)
def sync_company(
    self,
    company_id: str,
    triggered_by: str = "scheduled",
    external_task_id: Optional[str] = None,
) -> dict:
    """
    Sync all linked Codat connections for a single company.

    Parameters
    ----------
    company_id   : str     UUID of the FundSteward Company row
    triggered_by : str     "manual" | "scheduled" | "webhook"

    Returns a summary dict: {company_id, total_fetched, total_upserted, logs}.
    """
    cid = UUID(company_id)
    codat = SyncCodatClient()
    # When called from sync_company_manual, external_task_id carries the
    # manual task's ID so that SyncLog rows are stamped with the ID that
    # the API returned to the frontend for polling.
    task_id = external_task_id or self.request.id or ""

    logger.info(
        "sync_company started | task_id=%s | company_id=%s | triggered_by=%s",
        task_id,
        company_id,
        triggered_by,
    )

    with _SyncSession() as db:
        try:
            connections: List[CodatConnection] = (
                db.execute(
                    select(CodatConnection).where(
                        CodatConnection.company_id == cid,
                        CodatConnection.status == ConnectionStatus.LINKED,
                        CodatConnection.codat_connection_id.isnot(None),
                    )
                )
                .scalars()
                .all()
            )

            if not connections:
                logger.info(
                    "No linked connections | company_id=%s", company_id
                )
                return {
                    "company_id": company_id,
                    "total_fetched": 0,
                    "total_upserted": 0,
                    "connections_synced": 0,
                }

            total_fetched = 0
            total_upserted = 0
            log_ids: List[str] = []

            for conn in connections:
                try:
                    log = _sync_single_connection(
                        db=db,
                        codat=codat,
                        company_id=cid,
                        conn=conn,
                        task_id=task_id,
                        triggered_by=triggered_by,
                    )
                    total_fetched += log.transactions_fetched
                    total_upserted += log.transactions_upserted
                    log_ids.append(str(log.id))

                except CodatAuthError:
                    # Bad API key — no point retrying, alert needs human fix
                    logger.critical(
                        "Codat auth error — check CODAT_API_KEY | company_id=%s",
                        company_id,
                    )
                    db.commit()
                    raise  # do NOT retry

                except CodatDataNotReady:
                    # Retry sooner than the default backoff
                    db.commit()
                    raise self.retry(countdown=30)

                except CodatRateLimitError as exc:
                    db.commit()
                    raise self.retry(
                        exc=exc,
                        countdown=getattr(exc, "retry_after", 60),
                    )

                except CodatAPIError as exc:
                    # Transient Codat error — retry with exponential backoff
                    attempt = self.request.retries + 1
                    logger.warning(
                        "Codat API error | company_id=%s | attempt=%d | %s",
                        company_id,
                        attempt,
                        exc,
                    )
                    db.commit()
                    raise self.retry(
                        exc=exc,
                        countdown=_retry_countdown(attempt),
                    )

                except SoftTimeLimitExceeded:
                    logger.error(
                        "Soft time limit exceeded | company_id=%s | connection=%s",
                        company_id,
                        conn.codat_connection_id,
                    )
                    db.rollback()
                    raise

                except Exception:
                    # Unexpected error — log and continue with remaining connections
                    logger.exception(
                        "Unexpected sync error | company_id=%s | codat_connection_id=%s",
                        company_id,
                        conn.codat_connection_id,
                    )

            db.commit()

        except Exception:
            db.rollback()
            raise

    result = {
        "company_id": company_id,
        "total_fetched": total_fetched,
        "total_upserted": total_upserted,
        "connections_synced": len(connections),
        "sync_log_ids": log_ids,
    }
    logger.info(
        "sync_company complete | task_id=%s | company_id=%s | fetched=%d | upserted=%d",
        task_id,
        company_id,
        total_fetched,
        total_upserted,
    )
    return result


@celery_app.task(
    name="app.tasks.sync_jobs.sync_company_manual",
    bind=True,
    max_retries=3,
    rate_limit=settings.CELERY_SYNC_RATE_LIMIT,
    queue="sync_high",
)
def sync_company_manual(self, company_id: str) -> dict:
    """
    Manual sync triggered by the user via the API.

    Routes to the `sync_high` queue so it preempts scheduled background
    syncs.

    Task ID propagation
    -------------------
    `external_task_id=self.request.id` is passed to `sync_company` so
    that every SyncLog row written by `_sync_single_connection` is stamped
    with this manual task's ID — the same ID the API returned to the frontend
    for polling.

    Unlike the previous implementation (which used `.apply()` and blocked
    the worker synchronously), we now dispatch with `apply_async` so the
    `sync_high` worker is freed immediately.  The frontend polls
    GET /transactions/sync/{task_id} which reads SyncLog.status directly,
    so there is no dependency on the Celery result of *this* task.
    """
    sync_company.apply_async(
        args=[company_id],
        kwargs={
            "triggered_by": SyncTrigger.MANUAL,
            "external_task_id": self.request.id,
        },
        queue="sync_high",
    )
    return {"dispatched": True, "task_id": self.request.id}


@celery_app.task(
    name="app.tasks.sync_jobs.sync_all_companies",
    queue="default",
)
def sync_all_companies() -> dict:
    """
    Scheduled beat task: fan out one `sync_company` task per company that is
    **due** for a sync, in parallel using a Celery group.

    Plan-based sync gating
    ----------------------
    The beat fires every BEAT_INTERVAL_MINUTES (15 min by default).
    Whether any given company is actually synced depends on its plan:

      free        → sync no more often than every 24 hours
      pro         → sync no more often than every 60 minutes
      enterprise  → sync no more often than every 15 minutes

    "Due" is determined by comparing now() against the latest
    CodatConnection.last_synced_at for the company.  If a company has never
    synced (NULL), it is always eligible.

    Using `group()` means eligible tasks are sent to the broker atomically
    and workers process them concurrently — critical for scaling to hundreds
    of tenants.
    """
    now = _now()
    company_ids_to_sync: List[str] = []

    with _SyncSession() as db:
        # For each company: get its plan and the most recent connection sync time
        rows = db.execute(
            select(
                Company.id,
                func.coalesce(Subscription.plan, "free").label("plan"),
                func.max(CodatConnection.last_synced_at).label("last_synced_at"),
            )
            .outerjoin(
                Subscription,
                Subscription.company_id == Company.id,
            )
            .outerjoin(
                CodatConnection,
                (CodatConnection.company_id == Company.id)
                & (CodatConnection.status == ConnectionStatus.LINKED),
            )
            .group_by(Company.id, Subscription.plan)
        ).all()

    for company_id, plan_name, last_synced_at in rows:
        plan = get_plan(plan_name or "free")
        interval_seconds = plan.sync_interval_minutes * 60

        if last_synced_at is None:
            # Never synced → always eligible regardless of plan
            should_sync = True
        else:
            # Ensure both datetimes are timezone-aware before subtracting
            aware_last = (
                last_synced_at.replace(tzinfo=timezone.utc)
                if last_synced_at.tzinfo is None
                else last_synced_at
            )
            elapsed = (now - aware_last).total_seconds()
            should_sync = elapsed >= interval_seconds

        if should_sync:
            company_ids_to_sync.append(str(company_id))
        else:
            logger.debug(
                "Skipping sync | company_id=%s | plan=%s | last_synced=%s | interval=%ds",
                company_id,
                plan_name,
                last_synced_at,
                interval_seconds,
            )

    if not company_ids_to_sync:
        logger.info("sync_all_companies: no companies due for sync")
        return {"enqueued": 0}

    sync_group = group(
        sync_company.s(cid, triggered_by=SyncTrigger.SCHEDULED)
        for cid in company_ids_to_sync
    )
    result = sync_group.delay()

    logger.info(
        "sync_all_companies: enqueued %d/%d company syncs | group_id=%s",
        len(company_ids_to_sync),
        len(rows),
        result.id,
    )
    return {
        "enqueued": len(company_ids_to_sync),
        "total_companies": len(rows),
        "group_id": result.id,
    }
