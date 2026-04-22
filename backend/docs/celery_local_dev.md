# Running Redis + Celery Locally

This guide covers everything needed to run the full background sync pipeline
on a local machine for development and testing.

---

## Prerequisites

| Tool | Install |
|------|---------|
| Python 3.12 | `winget install Python.Python.3.12` (Windows) or `brew install python@3.12` (macOS) |
| Redis | See below |
| PostgreSQL | `winget install PostgreSQL.PostgreSQL` or Docker |
| `psycopg2` | Installed via `requirements.txt` |

---

## 1. Start Redis

### Docker (recommended — no install required)

```bash
docker run -d --name redis-fundsteward \
  -p 6379:6379 \
  redis:7-alpine

# Verify it's running
docker exec redis-fundsteward redis-cli ping
# → PONG
```

### Windows (native)

Download from [https://github.com/microsoftarchive/redis/releases](https://github.com/microsoftarchive/redis/releases)
or use WSL2:

```bash
# Inside WSL2
sudo apt-get install redis-server
sudo service redis-server start
redis-cli ping   # → PONG
```

### macOS (Homebrew)

```bash
brew install redis
brew services start redis
redis-cli ping   # → PONG
```

---

## 2. Set Up the Python Environment

```bash
cd backend

# Create and activate virtual environment
python -m venv .venv
# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1
# macOS / Linux
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

---

## 3. Configure Environment Variables

```bash
cp .env.example .env
```

Edit `.env` — the minimum required values:

```dotenv
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/fundsteward
REDIS_URL=redis://localhost:6379/0
CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/1
SECRET_KEY=dev-secret-change-me
CODAT_API_KEY=your_base64_api_key
```

> **CODAT_API_KEY** must be the raw API key base64-encoded.
> From the Codat portal: Settings → API keys → copy the value.

---

## 4. Run Database Migrations

```bash
cd backend
alembic upgrade head
```

This creates all tables including `sync_logs` (added in prompt 3).

---

## 5. Start the FastAPI Server

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

---

## 6. Start Celery Workers

Open **separate terminal windows** for each component.

### Development — single worker processing all queues

```bash
cd backend
celery -A app.tasks.celery_app worker \
  --queues=default,sync,sync_high \
  --loglevel=info \
  --concurrency=4
```

### Production — dedicated workers per queue

**High-priority worker** (manual user-triggered syncs):

```bash
celery -A app.tasks.celery_app worker \
  --queues=sync_high \
  --concurrency=2 \
  --loglevel=info \
  --hostname=worker-high@%h
```

**Background sync worker** (scheduled syncs):

```bash
celery -A app.tasks.celery_app worker \
  --queues=default,sync \
  --concurrency=4 \
  --loglevel=info \
  --hostname=worker-sync@%h
```

---

## 7. Start the Beat Scheduler

The beat process fires `sync_all_companies` every `SYNC_INTERVAL_MINUTES`
minutes (default: 60). **Run exactly one beat instance** — multiple instances
would enqueue duplicate tasks.

```bash
cd backend
celery -A app.tasks.celery_app beat \
  --loglevel=info
```

---

## 8. Monitor with Celery Flower (Optional)

[Flower](https://flower.readthedocs.io/) is a real-time Celery task monitor.

```bash
pip install flower
celery -A app.tasks.celery_app flower \
  --port=5555 \
  --broker=redis://localhost:6379/0
```

Open [http://localhost:5555](http://localhost:5555) to see:
- Active / reserved / completed tasks
- Per-worker throughput
- Task history and retries
- Queue depths

---

## 9. Trigger a Manual Sync (Test)

With the API server running, trigger a sync via the API:

```bash
# 1. Get a token
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","password":"yourpassword"}' \
  | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# 2. Trigger sync
curl -X POST http://localhost:8000/api/v1/transactions/sync \
  -H "Authorization: Bearer $TOKEN"
# → {"task_id": "abc123", "status": "queued", "queue": "sync_high"}

# 3. Poll status
curl http://localhost:8000/api/v1/transactions/sync/abc123 \
  -H "Authorization: Bearer $TOKEN"
# → {"task_id": "abc123", "status": "SUCCESS", "result": {...}}

# 4. View sync history
curl http://localhost:8000/api/v1/transactions/sync-history \
  -H "Authorization: Bearer $TOKEN"
```

---

## 10. Trigger Tasks Directly from Python Shell

```python
# In a Python REPL with the virtual environment activated:
import os, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "")   # not needed for Celery

from app.tasks.sync_jobs import sync_company, sync_all_companies

# Fire a single company sync synchronously (no worker needed):
result = sync_company.apply(args=["your-company-uuid-here"], kwargs={"triggered_by": "manual"})
print(result.get())

# Fire all companies via the broker (worker must be running):
sync_all_companies.delay()
```

---

## 11. Inspect the SyncLog Table

After a sync, query the `sync_logs` table to see the audit trail:

```sql
-- Most recent syncs
SELECT id, status, triggered_by, transactions_fetched, transactions_upserted,
       duration_seconds, error_message, started_at
FROM sync_logs
ORDER BY started_at DESC
LIMIT 20;

-- Failed syncs today
SELECT * FROM sync_logs
WHERE status = 'failed'
  AND started_at >= CURRENT_DATE;

-- Inspect raw Codat payload for a specific sync
SELECT raw_payload -> 'transactions' -> 0
FROM sync_logs
WHERE id = 'your-sync-log-uuid';
```

---

## 12. Queue Architecture Summary

```
Redis broker
├── default       ← sync_all_companies (beat dispatcher)
├── sync          ← sync_company (scheduled background)
└── sync_high     ← sync_company_manual (user-triggered, runs first)
```

Manual syncs (triggered via `POST /transactions/sync`) are always routed to
`sync_high` so they preempt the background queue without needing a separate
worker in development.

---

## 13. Docker Compose (Full Stack)

To run everything together:

```bash
# From the project root
docker compose up --build

# In a separate terminal, run migrations once
docker compose exec api alembic upgrade head
```

Services started: `db`, `redis`, `api`, `worker`, `beat`, `frontend`.
