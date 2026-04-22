# FundSteward

A production-ready multi-tenant financial data SaaS platform that syncs accounting data from QuickBooks via the [Codat API](https://docs.codat.io/).

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend API | FastAPI (Python 3.12) |
| Database | PostgreSQL 16 + SQLAlchemy 2 (async) |
| Migrations | Alembic |
| Background jobs | Celery 5 + Redis |
| Frontend | Next.js 14 (App Router) + TypeScript |
| Styling | Tailwind CSS |
| Auth | JWT (access + refresh tokens) |
| Accounting data | Codat API → QuickBooks Online |

---

## Project Structure

```
fundsteward/
├── backend/
│   ├── app/
│   │   ├── api/v1/endpoints/   # Route handlers
│   │   ├── core/               # Config, security, dependencies, exceptions
│   │   ├── db/                 # Session, base models, Alembic migrations
│   │   ├── models/             # SQLAlchemy ORM models
│   │   ├── schemas/            # Pydantic request/response schemas
│   │   ├── services/           # Business logic layer
│   │   ├── tasks/              # Celery app + tasks
│   │   └── main.py             # FastAPI app factory
│   ├── tests/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── app/                # Next.js App Router pages
│   │   │   ├── (auth)/         # Login + Signup
│   │   │   └── (dashboard)/    # Dashboard, Transactions, Connect
│   │   ├── components/         # Reusable UI + layout components
│   │   ├── hooks/              # React Query hooks
│   │   ├── lib/                # API client, auth helpers, utilities
│   │   └── types/              # Shared TypeScript types
│   ├── Dockerfile
│   └── package.json
├── docker-compose.yml
└── README.md
```

---

## Quick Start (Docker)

```bash
# 1. Copy env files
cp backend/.env.example backend/.env
cp frontend/.env.local.example frontend/.env.local

# 2. Fill in your secrets in backend/.env
#    - SECRET_KEY (random 32+ char string)
#    - CODAT_API_KEY (from Codat dashboard)

# 3. Spin up all services
docker compose up --build

# 4. Run database migrations (in a new terminal)
docker compose exec api alembic -c app/db/migrations/alembic.ini upgrade head

# 5. Open the app
#    Frontend:  http://localhost:3000
#    API docs:  http://localhost:8000/docs
```

---

## Local Development (without Docker)

### Backend

```bash
cd backend
python -m venv .venv
# Windows:
.\.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env  # fill in values

# Start Postgres and Redis locally, then:
alembic -c app/db/migrations/alembic.ini upgrade head
uvicorn app.main:app --reload

# In separate terminals:
celery -A app.tasks.celery_app worker --loglevel=info
celery -A app.tasks.celery_app beat --loglevel=info
```

### Frontend

```bash
cd frontend
npm install
cp .env.local.example .env.local
npm run dev
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/auth/signup` | Create account |
| POST | `/api/v1/auth/login` | Get tokens |
| POST | `/api/v1/auth/refresh` | Refresh access token |
| GET | `/api/v1/auth/me` | Current user |
| POST | `/api/v1/companies` | Create company |
| GET | `/api/v1/companies/me` | Get my company |
| PATCH | `/api/v1/companies/me` | Update company |
| POST | `/api/v1/connections/initiate` | Start Codat Link |
| GET | `/api/v1/connections` | List connections |
| POST | `/api/v1/connections/webhook` | Codat webhook receiver |
| GET | `/api/v1/transactions` | List transactions (paginated) |
| POST | `/api/v1/transactions/sync` | Trigger manual sync |
| GET | `/api/v1/transactions/sync/{task_id}` | Poll sync status |

---

## Codat Setup

1. Sign up at [app.codat.io](https://app.codat.io)
2. Copy your API key from **Settings → API keys**
3. The key must be **Base64-encoded** — set it as `CODAT_API_KEY` in `.env`
4. In Codat dashboard, add your webhook URL:
   `https://your-domain.com/api/v1/connections/webhook`
5. Enable the `DataConnectionStatusChanged` event

---

## Multi-Tenancy Model

Every `User` belongs to a `Company`. All database queries are scoped by `company_id`:

- `Transaction.company_id` — enforced at query level
- `CodatConnection.company_id` — one Codat company per tenant
- Auth middleware injects `current_user` with their `company_id`

---

## Future: Stripe Billing

The `Company` model already carries `stripe_customer_id`, `stripe_subscription_id`, and `subscription_status` columns, ready for billing integration.

---

## Running Tests

```bash
cd backend
pytest
```
"# fundsteward" 
