# FundSteward

A production-ready multi-tenant financial data SaaS platform that syncs accounting data from QuickBooks via the [Codat API](https://docs.codat.io/), with built-in Stripe subscription billing.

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
| Auth | JWT (access + refresh tokens, httpOnly cookie) |
| Accounting data | Codat API → QuickBooks Online |
| Billing | Stripe (Checkout, Billing Portal, webhooks) |
| Rate limiting | slowapi |
| Reverse proxy | nginx (TLS, routing, security headers) |

---

## Project Structure

```
fundsteward/
├── backend/
│   ├── app/
│   │   ├── api/v1/endpoints/   # Route handlers
│   │   ├── core/               # Config, enums, security, dependencies, exceptions
│   │   ├── db/                 # Session, base models, Alembic migrations
│   │   ├── models/             # SQLAlchemy ORM models
│   │   ├── schemas/            # Pydantic request/response schemas
│   │   ├── services/           # Business logic layer
│   │   ├── tasks/              # Celery app + tasks
│   │   └── main.py             # FastAPI app factory + health check
│   ├── tests/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── app/                # Next.js App Router pages
│   │   │   ├── (auth)/         # Login + Signup
│   │   │   ├── (dashboard)/    # Dashboard, Transactions, Connect
│   │   │   └── api/auth/       # Route Handlers: login, signup, refresh, logout
│   │   ├── components/         # Reusable UI + layout components
│   │   ├── hooks/              # React Query hooks
│   │   ├── lib/                # API client, auth helpers, utilities
│   │   └── types/              # Shared TypeScript types
│   ├── Dockerfile
│   └── package.json
├── nginx/
│   └── nginx.conf              # Reverse proxy config (TLS, routing, rate limiting)
├── docker-compose.yml          # Development stack
├── docker-compose.prod.yml     # Production stack (nginx, standalone Next.js, no bind-mounts)
└── README.md
```

---

## Quick Start (Docker — Development)

```bash
# 1. Copy env files
cp backend/.env.example backend/.env
cp frontend/.env.local.example frontend/.env.local

# 2. Fill in your secrets in backend/.env
#    - SECRET_KEY            (random 32+ char string: openssl rand -hex 32)
#    - CODAT_API_KEY         (from Codat dashboard)
#    - STRIPE_SECRET_KEY     (from Stripe dashboard, sk_test_... for dev)
#    - STRIPE_WEBHOOK_SECRET (from Stripe CLI or dashboard)
#    - STRIPE_PRO_PRICE_ID / STRIPE_ENTERPRISE_PRICE_ID

# 3. Spin up all services
docker compose up --build

# 4. Run database migrations (first time only)
docker compose exec api alembic -c app/db/migrations/alembic.ini upgrade head

# 5. Open the app
#    Frontend:  http://localhost:3000
#    API docs:  http://localhost:8000/docs
#    Health:    http://localhost:8000/health
```

---

## Production Deployment (Docker)

```bash
# 1. Copy and fill in environment files
cp .env.example .env                          # project-level (POSTGRES_PASSWORD, API_URL)
cp backend/.env.example backend/.env          # backend secrets (Stripe, Codat, SECRET_KEY, ALLOWED_ORIGINS)

# 2. Update nginx/nginx.conf — replace YOUR_DOMAIN with your real domain

# 3. Obtain TLS certificates (first deploy only)
docker compose -f docker-compose.prod.yml run --rm certbot certonly \
  --webroot --webroot-path=/var/www/certbot \
  -d yourdomain.com -d www.yourdomain.com

# 4. Start the production stack
docker compose -f docker-compose.prod.yml up -d --build

# 5. Run migrations
docker compose -f docker-compose.prod.yml exec api \
  alembic -c app/db/migrations/alembic.ini upgrade head

# 6. Register your Stripe webhook endpoint in the Stripe dashboard:
#    https://yourdomain.com/api/v1/billing/webhook
#    Events: checkout.session.completed, customer.subscription.*,
#            invoice.payment_succeeded, invoice.payment_failed
```

> **TLS renewal** — Certbot renews automatically inside the `certbot` service every 12 hours.  
> After renewal, reload nginx: `docker compose -f docker-compose.prod.yml exec nginx nginx -s reload`

---

## Local Development (without Docker)

### Backend

```bash
cd backend
python -m venv .venv
# Windows:  .\.venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env  # fill in values

# Start Postgres and Redis locally, then:
alembic -c app/db/migrations/alembic.ini upgrade head
uvicorn app.main:app --reload

# In separate terminals (must consume all three queues):
celery -A app.tasks.celery_app worker --loglevel=info --queues=default,sync,sync_high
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

### Auth
| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/auth/signup` | Create account |
| POST | `/api/v1/auth/login` | Get tokens |
| POST | `/api/v1/auth/refresh` | Refresh access token |
| GET | `/api/v1/auth/me` | Current user |

### Companies
| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/companies` | Create company |
| GET | `/api/v1/companies/me` | Get my company |
| PATCH | `/api/v1/companies/me` | Update company |

### Connections
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/connections/codat-link` | Get Codat Link URL (creates company if needed) |
| GET | `/api/v1/connections` | List connections |
| POST | `/api/v1/connections/webhook` | Codat webhook receiver |

### Transactions
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/transactions` | List transactions (paginated, filterable) |
| GET | `/api/v1/transactions/summary` | Aggregate stats + category breakdown |
| POST | `/api/v1/transactions/sync` | Trigger manual sync |
| GET | `/api/v1/transactions/sync/{task_id}` | Poll sync status |

### Billing
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/billing/plans` | List plans with features and pricing |
| GET | `/api/v1/billing/subscription` | Current subscription status |
| POST | `/api/v1/billing/checkout` | Create Stripe Checkout Session |
| POST | `/api/v1/billing/portal` | Create Stripe Billing Portal Session |
| POST | `/api/v1/billing/cancel` | Cancel subscription at period end |
| POST | `/api/v1/billing/webhook` | Stripe webhook receiver |

### System
| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Deep health check (DB + Redis) |

---

## Subscription Plans

| Plan | Price | Sync Interval | Connections |
|------|-------|--------------|-------------|
| Free | $0 | Daily | 1 |
| Pro | $49/mo | Hourly | 5 |
| Enterprise | $199/mo | 15 minutes | Unlimited |

Plan limits are enforced at both the API layer (connection count) and the Celery scheduler (sync frequency).

---

## Codat Setup

1. Sign up at [app.codat.io](https://app.codat.io)
2. Copy your API key from **Settings → API keys**
3. The key must be **Base64-encoded** — set it as `CODAT_API_KEY` in `.env`
4. In the Codat dashboard, add your webhook URL:
   `https://yourdomain.com/api/v1/connections/webhook`
5. Enable the `DataConnectionStatusChanged` event

---

## Stripe Setup

1. Sign up at [dashboard.stripe.com](https://dashboard.stripe.com)
2. Create two products (Pro and Enterprise) with monthly prices
3. Copy the **Price IDs** into `STRIPE_PRO_PRICE_ID` / `STRIPE_ENTERPRISE_PRICE_ID`
4. Set `STRIPE_SECRET_KEY` (`sk_test_...` for dev, `sk_live_...` for production)
5. Register the webhook endpoint and copy the signing secret to `STRIPE_WEBHOOK_SECRET`
6. Use the [Stripe CLI](https://stripe.com/docs/stripe-cli) to forward webhooks locally:
   ```bash
   stripe listen --forward-to localhost:8000/api/v1/billing/webhook
   ```

---

## Security Notes

- **Access tokens** are stored in `sessionStorage` (cleared on tab close, 15-min TTL)
- **Refresh tokens** are stored in `httpOnly; Secure; SameSite=Strict` cookies via Next.js Route Handlers — never accessible to JavaScript
- **Rate limiting** on auth endpoints: 10 requests/minute per IP (both nginx and slowapi layers)
- **Stripe webhooks** are verified with HMAC-SHA256 signature and protected against duplicate delivery via the `processed_webhook_events` idempotency table
- **Multi-tenancy** is enforced at the query level — every database query is scoped by `company_id`

---

## Multi-Tenancy Model

Every `User` belongs to a `Company`. All database queries are scoped by `company_id`:

- `Transaction.company_id` — enforced at the query and service layers
- `CodatConnection.company_id` — one or more Codat connections per tenant
- `Subscription.company_id` — unique constraint (one subscription per company)
- Auth middleware injects `current_user` with `company_id` for every request

---

## Running Tests

```bash
cd backend
pytest
```

---

## Acknowledgements

Built with [FastAPI](https://fastapi.tiangolo.com/), [Next.js](https://nextjs.org/), [Codat](https://www.codat.io/), and [Stripe](https://stripe.com/).
