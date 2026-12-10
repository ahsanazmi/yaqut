# Calligraphy Marketplace

A multi-vendor marketplace for calligraphy and Islamic art. There are three modules (customer storefront, seller centre and admin console), and all of them run on one FastAPI backend and one PostgreSQL database.

| Area | Stack |
|---|---|
| Frontend | Next.js 16 (App Router, `cacheComponents`), TypeScript, Tailwind v4, shadcn/ui (base-ui), TanStack Query |
| Backend | FastAPI, Pydantic v2, async SQLAlchemy 2 + asyncpg, Alembic, JWT + RBAC |
| Jobs | Celery worker + beat on Redis, transactional outbox |
| Infra | PostgreSQL 17, Redis 7, S3-compatible storage (SeaweedFS in dev), SMTP (Mailpit in dev) or Resend, Razorpay |

More documentation:

- [docs/ARCHITECTURE_PLAN.md](docs/ARCHITECTURE_PLAN.md) covers the design, schema and decisions.
- [docs/PROGRESS.md](docs/PROGRESS.md) records what is built, what is verified and what is not yet verified.
- API reference (OpenAPI): `http://localhost:8000/api/v1/docs` while the API is running.

## Repository layout

```
backend/            FastAPI app (app/modules/<domain>/{models,router,service,handlers}.py)
  alembic/          migrations 0001…0009 (the only way the schema changes)
  tests/            pytest suite against a real PostgreSQL test database
frontend/           Next.js app (src/app/(storefront), src/app/seller, src/app/admin)
infra/              init SQL for Postgres, SeaweedFS S3 config
docker-compose.yml  postgres, redis, mailpit, seaweedfs (+ backend/worker under the "app" profile)
Makefile            common commands
```

## Local development

### Prerequisites

- Docker with the Compose plugin
- Python 3.13
- Node.js 20 or later with npm

### 1. Configure

```bash
cp .env.example .env                       # backend settings (dev defaults work as-is)
cp frontend/.env.example frontend/.env.local
```

### 2. Start the infrastructure

```bash
make infra    # Postgres :5433, Redis :6380, Mailpit :8025 (UI) / :1025 (SMTP), SeaweedFS S3 :8333
```

The ports differ from the usual defaults so they don't clash with a local Postgres or Redis. The `calligraphy_test` database is created automatically on the first start.

### 3. Backend

Run it either on the host:

```bash
cd backend
python3.13 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cd .. && make api       # applies migrations, then runs uvicorn on :8000 with reload
make worker             # in a second terminal: Celery worker + beat
```

or in Docker:

```bash
make up                 # builds and runs backend (:8000) + worker alongside the infra
```

Create the first administrator (you will be prompted for a password if you omit `--password`):

```bash
cd backend && .venv/bin/python -m app.cli create-admin --email admin@example.com --name "Admin"
# docker: docker compose exec backend python -m app.cli create-admin --email admin@example.com
```

### 4. Frontend

```bash
cd frontend
npm install
npm run dev             # http://localhost:3000
```

The browser only calls `/api/*` on the site's own origin. Next.js forwards those requests to `API_INTERNAL_URL`, which keeps the auth cookies first-party.

### 5. Demo data (optional)

```bash
cd backend && .venv/bin/python -m app.cli seed-demo
# docker: docker compose exec backend python -m app.cli seed-demo
```

This creates an admin, two artists with stores, a pending seller application, two customers, 12 live products with generated artwork, orders in every state, reviews (one reported), message threads, the coupon `WELCOME10`, FAQs and policy pages. Every account uses the password `Demo1234`: `admin@example.com`, `noor@example.com`, `zaid@example.com`, `ayesha@example.com`, `imran@example.com`. The command refuses to run with `ENVIRONMENT=production` and does nothing if the demo admin already exists.

### 6. Try it out

1. Register a customer at `/register`. Verification emails show up in Mailpit at http://localhost:8025.
2. Apply to sell at `/sell`, then approve the application as admin under `/admin/sellers`.
3. As the seller, create a product in `/seller/products` and submit it. As admin, approve it under `/admin/products`.
4. Buy it from the storefront. Use COD, or Razorpay test mode once its keys are set.
5. Fulfil the order in `/seller/orders`. After delivery, the customer can review the piece from `/account/reviews`.

## Commands

| Command | What it does |
|---|---|
| `make test` | backend test suite (needs `make infra`; rebuilds the test DB from migrations) |
| `make lint` | `ruff check` (backend) and `eslint` (frontend) |
| `cd frontend && npx tsc --noEmit` | frontend typecheck |
| `cd frontend && npm run build` | production build |
| `make migration m="add x"` | autogenerate a migration; review it before committing |
| `make migrate` | apply migrations |
| `cd backend && .venv/bin/alembic check` | confirm the models and migrations match |
| `make types` | regenerate TS types from the running API's OpenAPI schema |

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs ruff + pytest on the backend and lint + typecheck + build on the frontend.

## Configuration

All backend settings come from environment variables; `.env.example` lists them with comments. The important ones:

| Variable | Notes |
|---|---|
| `ENVIRONMENT` | Set to `production` in production. The API then **refuses to start** with dev `JWT_SECRET` or `DATA_ENCRYPTION_KEY` values, or with `COOKIE_SECURE=false`. |
| `JWT_SECRET` | `python -c "import secrets;print(secrets.token_urlsafe(48))"` |
| `DATA_ENCRYPTION_KEY` | Fernet key that encrypts PAN numbers, payout accounts and marketplace credentials. Generate it with `python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"`. **Back it up.** Losing it makes that data unreadable. |
| `DATABASE_URL`, `REDIS_URL` | Connection URLs. The database URL must use `postgresql+asyncpg://`. |
| `PUBLIC_SITE_URL`, `CORS_ORIGINS`, `COOKIE_DOMAIN` | the public origin(s) |
| `S3_*` | Any S3-compatible store (AWS S3, Cloudflare R2, MinIO). The public bucket holds product, store and review images; the private bucket holds KYC documents, served only through short-lived presigned URLs. The buckets are created at startup if they are missing. |
| `EMAIL_BACKEND` | `smtp` (with `SMTP_*`), `resend` (with `RESEND_API_KEY`) or `console` |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | Razorpay keys. Online payments stay off until these are set. |
| `COD_ENABLED` | cash on delivery |
| `MARKETPLACE_LIVE_PUBLISHING` | Keep this `false`. Only the sandbox adapter exists today (see below). |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | optional Google login |

Frontend (`frontend/.env.local`):

| Variable | Notes |
|---|---|
| `API_INTERNAL_URL` | backend origin as seen from the Next.js server |
| `NEXT_PUBLIC_SITE_URL` | canonical URL (metadata, sitemap) |
| `NEXT_PUBLIC_RAZORPAY_KEY_ID` | Public key ID only. Secrets never go in the frontend. |

Operational settings that admins change at runtime (commission default, return window, tax rates and so on) live in `/admin/settings`, not in env vars.

## Deployment

The app has five long-running processes:

1. **API**: `uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips "*"` (the backend Dockerfile's default command). You can run several replicas.
2. **Worker**: `celery -A app.workers.celery_app worker -l info`. You can run several replicas.
3. **Beat**: `celery -A app.workers.celery_app beat -l info`. Run **exactly one**. In dev, `worker -B` combines worker and beat, which is fine on a single machine. In production, run beat as its own process.
4. **Web**: `npm ci && npm run build && npm run start` (Next.js on :3000).
5. **Managed services**: PostgreSQL 17, Redis, S3-compatible storage, SMTP or Resend.

### Steps

1. Provision Postgres, Redis and a bucket pair. Set every variable from the configuration table above, with `ENVIRONMENT=production` and `COOKIE_SECURE=true`.
2. Build the backend image from `backend/Dockerfile`.
3. Run `alembic upgrade head` as a release step before the new API version takes traffic. Migrations are forward-only in production; take a database backup first.
4. Create the first admin with `python -m app.cli create-admin`.
5. Put a reverse proxy (nginx, Caddy or a cloud load balancer) with TLS in front of everything, on **one origin**:
   - `/api/*` goes to the API on :8000.
   - Everything else goes to Next.js on :3000.

   Same-origin routing keeps the HttpOnly auth cookies and the CSRF double-submit working. Forward `X-Forwarded-For` and `X-Forwarded-Proto`.
6. In the Razorpay dashboard, add the webhook `https://<your-domain>/api/v1/payments/razorpay/webhook` with the same secret as `RAZORPAY_WEBHOOK_SECRET`. Subscribe to the payment and refund events. Webhooks are signature-checked and deduplicated, so retries are safe.
7. Configure your email domain's SPF/DKIM for the `EMAIL_FROM` address.
8. Point health checks at `GET /api/v1/health` (liveness) and `GET /api/v1/ready` (readiness, checks dependencies).

### Scheduled jobs (Celery beat)

| Task | Interval | What it does |
|---|---|---|
| outbox relay | 10 s | delivers domain events (emails, notifications, marketplace stock pushes) |
| expire unpaid orders | 60 s | releases stock held by abandoned online checkouts |
| expire reservations | 120 s | releases stale inventory reservations |
| marketplace.run_jobs | 15 s | runs queued marketplace sync jobs |
| retry refunds | 10 min | retries failed Razorpay refunds |
| marketplace.schedule_imports | 5 min | queues order imports for connected marketplace accounts |
| auto-cancel unaccepted | 15 min | cancels parcels sellers have not accepted within 72 h |
| release matured funds | 1 h | moves seller earnings from pending to available after the return window |

If beat stops, payments still work, but stock stays reserved longer than it should, events queue up in the outbox, and seller funds are not released. **Monitor it.**

### Backups

- Take daily PostgreSQL backups with point-in-time recovery if you can.
- Version or replicate the S3 buckets.
- Store `DATA_ENCRYPTION_KEY` and `JWT_SECRET` in a secrets manager, never in the image or the repo.

## Integrations: current status

| Integration | Status |
|---|---|
| Razorpay | Order creation, checkout signature verification, server-side capture and amount check, refunds and webhooks are implemented. They are tested against an in-process fake of the REST API with real HMAC signatures, but **not yet against Razorpay test mode**. Card data never touches this system. |
| Email | SMTP verified locally with Mailpit. Resend is implemented but untested without a key. |
| S3 storage | Verified with SeaweedFS. |
| Marketplaces | **Sandbox adapter only.** Amazon.in, Flipkart, Etsy, Meesho, Shopify and eBay are listed with their access requirements but stay disabled: each needs an adapter written against its official API after you get approved access. Nothing is published to a real marketplace. |
| Couriers | Manual: sellers enter the carrier and tracking number. Aggregator APIs are not integrated. |
| Payouts | Recorded manually: an admin makes the bank transfer and enters the UTR. |
| Google login | Code is present but untested without credentials. |

[docs/PROGRESS.md](docs/PROGRESS.md) keeps the full list of items not yet verified.

## Security notes

- Roles and permissions are enforced on the server for every endpoint. Customers cannot reach seller or admin routes. Sellers only see their own products, orders and ledger (other sellers' resources return 404). Admin actions need specific permissions and are written to the audit log.
- Inventory is reserved with atomic conditional updates, which prevents overselling across checkout and imported marketplace orders.
- Uploaded images are decoded and re-encoded with metadata stripped. KYC files are private.
- Chat messages mask email addresses and phone numbers. Reviews and messages are rate-limited and strip HTML.
