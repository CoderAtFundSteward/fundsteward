"""
sync_tasks.py — backward compatibility shim.

All task logic has moved to `sync_jobs.py`.  This module re-exports the
primary task functions under their old fully-qualified names so that:

  1. Existing Celery result records (stored in Redis) that reference
     "app.tasks.sync_tasks.sync_company" continue to resolve.
  2. Any code that imported from this module directly still works.

Do not add new task logic here; use sync_jobs.py instead.
"""
from app.tasks.sync_jobs import (  # noqa: F401
    sync_all_companies,
    sync_company,
    sync_company_manual,
)

# Register aliases so Celery can find tasks by their old names
sync_company.name = "app.tasks.sync_tasks.sync_company"
sync_all_companies.name = "app.tasks.sync_tasks.sync_all_companies"
