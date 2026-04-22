"""
Celery application factory for FundSteward.

Queue architecture
------------------
  default     – general-purpose tasks (low priority)
  sync         – scheduled background syncs (normal priority, rate-limited)
  sync_high    – manually triggered syncs (high priority, runs ahead of sync)

Routing ensures manual "Sync now" requests from the UI preempt the
background scheduled syncs so users get timely feedback.

Worker startup commands (see docs/celery_local_dev.md for full guide):

  # Process all queues in one worker (development):
  celery -A app.tasks.celery_app worker --queues=default,sync,sync_high -l info

  # Dedicated high-priority worker (production):
  celery -A app.tasks.celery_app worker --queues=sync_high -c 2 -l info

  # Background sync worker (production):
  celery -A app.tasks.celery_app worker --queues=default,sync -c 4 -l info

  # Beat scheduler (one instance only):
  celery -A app.tasks.celery_app beat -l info
"""
from celery import Celery
from celery.schedules import crontab
from kombu import Exchange, Queue

from app.core.config import settings
from app.core.plans import BEAT_INTERVAL_MINUTES

# ── Queue definitions ─────────────────────────────────────────────────────────

_default_exchange = Exchange("default", type="direct")
_sync_exchange = Exchange("sync", type="direct")

CELERY_QUEUES = (
    Queue("default", _default_exchange, routing_key="default"),
    Queue("sync", _sync_exchange, routing_key="sync"),
    Queue("sync_high", _sync_exchange, routing_key="sync_high"),
)

# ── Task routing ──────────────────────────────────────────────────────────────
# Maps task name patterns to queues.
# More specific routes are checked first.

CELERY_ROUTES = {
    # Manual (user-triggered) syncs → high-priority queue
    "app.tasks.sync_jobs.sync_company_manual": {
        "queue": "sync_high",
        "routing_key": "sync_high",
    },
    # Scheduled fan-out dispatcher → default queue (lightweight)
    "app.tasks.sync_jobs.sync_all_companies": {
        "queue": "default",
        "routing_key": "default",
    },
    # All other sync_jobs tasks → normal sync queue
    "app.tasks.sync_jobs.*": {
        "queue": "sync",
        "routing_key": "sync",
    },
    # Backward-compat names from sync_tasks.py
    "app.tasks.sync_tasks.*": {
        "queue": "sync",
        "routing_key": "sync",
    },
}

# ── Application factory ───────────────────────────────────────────────────────

celery_app = Celery(
    "fundsteward",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "app.tasks.sync_jobs",   # primary task module
        "app.tasks.sync_tasks",  # backward-compat shim
    ],
)

celery_app.conf.update(
    # ── Serialisation ────────────────────────────────────────────────────────
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],

    # ── Timezone ─────────────────────────────────────────────────────────────
    timezone="UTC",
    enable_utc=True,

    # ── Reliability ──────────────────────────────────────────────────────────
    # Acknowledge task only after it finishes (not when it starts).
    # Safe to enable because all tasks are idempotent (upsert logic).
    task_acks_late=True,
    # Re-queue tasks on worker crash/restart instead of losing them.
    task_reject_on_worker_lost=True,
    # Store task state so API can poll for completion.
    task_track_started=True,
    # Keep results for 24 hours.
    result_expires=86400,

    # ── Worker behaviour ─────────────────────────────────────────────────────
    # Fetch one task at a time — prevents a slow task from blocking prefetched tasks.
    worker_prefetch_multiplier=1,
    # Recycle child processes to prevent memory leaks in long-running workers.
    worker_max_tasks_per_child=settings.CELERY_WORKER_MAX_TASKS_PER_CHILD,

    # ── Task time limits ──────────────────────────────────────────────────────
    # Soft: sends SIGTERM → task can clean up (write SyncLog, close DB conn).
    # Hard: sends SIGKILL → last resort.
    task_soft_time_limit=settings.CELERY_TASK_SOFT_TIME_LIMIT,
    task_time_limit=settings.CELERY_TASK_TIME_LIMIT,

    # ── Queues & routing ─────────────────────────────────────────────────────
    task_queues=CELERY_QUEUES,
    task_routes=CELERY_ROUTES,
    task_default_queue="default",
    task_default_exchange="default",
    task_default_routing_key="default",
)

# ── Beat schedule ─────────────────────────────────────────────────────────────

celery_app.conf.beat_schedule = {
    # Fires every BEAT_INTERVAL_MINUTES (15 min — the enterprise plan interval).
    # sync_all_companies decides per-company whether the sync is actually due
    # based on the company's plan and last_synced_at, so free-plan companies
    # (24 h interval) are simply skipped on most runs.
    "scheduled-sync-all-companies": {
        "task": "app.tasks.sync_jobs.sync_all_companies",
        "schedule": crontab(minute=f"*/{BEAT_INTERVAL_MINUTES}"),
        "options": {"queue": "default"},
    },
}
