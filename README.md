# YAQUT

The online shop of YAQUT, a calligraphy and Islamic home-décor brand based in Aligarh. YAQUT owns its stock and sells its own products directly to customers. This is **not** a marketplace: there are no sellers, artist accounts, commissions or payouts. Suppliers are business contacts managed by the owner, not users of the system.

There are two modules, the customer storefront and the admin console. Both run on one FastAPI backend and one PostgreSQL database. Admin users are the owner and, optionally, staff with restricted roles (support, catalogue, finance).

| Area | Stack |
|---|---|
| Frontend | Next.js 16 (App Router, `cacheComponents`), TypeScript, Tailwind v4, shadcn/ui (base-ui), TanStack Query |
| Backend | FastAPI, Pydantic v2, async SQLAlchemy 2 + asyncpg, Alembic, JWT + RBAC |
| Jobs | Celery worker + beat on Redis, transactional outbox |
| Infra | PostgreSQL 17, Redis 7, S3-compatible storage (SeaweedFS in dev), SMTP (Mailpit in dev) or Resend, Razorpay |

More documentation:

- [docs/YAQUT_PHASE0_PLAN.md](docs/YAQUT_PHASE0_PLAN.md) is the approved plan for the single-owner platform, phase by phase.
- [docs/ARCHITECTURE_PLAN.md](docs/ARCHITECTURE_PLAN.md) is the original (marketplace) design. Parts of it are superseded by the YAQUT plan.
- [docs/PROGRESS.md](docs/PROGRESS.md) records what is built, what is verified and what is not yet verified.
- API reference (OpenAPI): `http://localhost:8000/api/v1/docs` while the API is running.

## Repository layout

```
backend/            FastAPI app (app/modules/<domain>/{models,router,service,handlers}.py)
  alembic/          migrations 0001…0011 (the only way the schema changes)
  tests/            pytest suite against a real PostgreSQL test database
frontend/           Next.js app (src/app/(storefront), src/app/admin)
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

This creates an owner account, two staff accounts, two customers, demo products with generated artwork (SKUs `DEMO-NN`, each marked "Demo product"), cash-on-delivery orders in several states, a support thread, the coupon `WELCOME10`, FAQs and **placeholder** policy pages. It creates **no reviews**: reviews only ever come from real customers. Every account uses the password `Demo1234`: `admin@example.com` (owner), `support@example.com`, `catalogue@example.com`, `ayesha@example.com`, `imran@example.com`. The command refuses to run with `ENVIRONMENT=production` and does nothing if the demo owner already exists.

The policy pages contain `[bracketed]` placeholders. The owner must fill in the real business details before launch; the system never invents an address, phone number or registration number.

### 6. Try it out

1. Register a customer at `/register`. Verification emails show up in Mailpit at http://localhost:8025.
2. As the owner, create a product in `/admin/products/new` with its opening stock, then publish it.
3. Buy it from the storefront. Use COD, or Razorpay test mode once its keys are set.
4. Work the order from `/admin/orders`: start processing, pack, record dispatch with the courier's tracking number, then mark it delivered.
5. After delivery, the customer can review the piece from `/account/reviews` and request a return within the return window. Reply to reviews and handle returns from `/admin/reviews` and `/admin/returns`.
6. Adjust stock with a reason, and see every movement, under `/admin/inventory`.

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
| `DATA_ENCRYPTION_KEY` | Fernet key that encrypts one-time tokens in queued events (and, later, stored provider credentials). Generate it with `python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"`. **Back it up.** Losing it makes that data unreadable. |
| `DATABASE_URL`, `REDIS_URL` | Connection URLs. The database URL must use `postgresql+asyncpg://`. |
| `PUBLIC_SITE_URL`, `CORS_ORIGINS`, `COOKIE_DOMAIN` | the public origin(s) |
| `S3_*` | Any S3-compatible store (AWS S3, Cloudflare R2, MinIO). The public bucket holds product, category and review images; the private bucket is reserved for documents such as supplier invoices and is served only through short-lived presigned URLs. Cloudflare R2 is the planned production store. The buckets are created at startup if they are missing. |
| `EMAIL_BACKEND` | `smtp` (with `SMTP_*`), `resend` (with `RESEND_API_KEY`) or `console` |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | Razorpay keys. Online payments stay off until these are set. |
| `COD_ENABLED` | cash on delivery |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | optional Google login |

Frontend (`frontend/.env.local`):

| Variable | Notes |
|---|---|
| `API_INTERNAL_URL` | backend origin as seen from the Next.js server |
| `NEXT_PUBLIC_SITE_URL` | canonical URL (metadata, sitemap) |
| `NEXT_PUBLIC_RAZORPAY_KEY_ID` | Public key ID only. Secrets never go in the frontend. |

Operational settings that admins change at runtime (shipping rates, COD limit, return window, GSTIN, homepage text and so on) live in `/admin/settings`, not in env vars.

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
| outbox relay | 10 s | delivers domain events (emails, in-app notifications) |
| expire unpaid orders | 60 s | releases stock held by abandoned online checkouts |
| expire reservations | 120 s | releases stale inventory reservations |
| retry refunds | 10 min | retries failed Razorpay refunds |

If beat stops, payments still work, but stock stays reserved longer than it should, and emails and notifications queue up in the outbox. **Monitor it.**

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
| Couriers | Manual: staff book the parcel with the courier and enter the carrier and tracking number. Shiprocket is planned behind the existing provider interface and is **not integrated**; the system never claims a PIN code is serviceable or invents tracking events. |
| COD refunds | Paid outside the system (bank/UPI) and recorded by an admin with the transfer reference. |
| Newsletter | Double opt-in sign-up, confirmation and one-click unsubscribe work. There is no campaign sending yet. |
| Google login | Code is present but untested without credentials. |

[docs/PROGRESS.md](docs/PROGRESS.md) keeps the full list of items not yet verified.

## Security notes

- Roles and permissions are enforced on the server for every endpoint. Customers cannot reach admin routes. Staff roles are limited to their area (support: orders, returns, messages and reviews; catalogue: products, categories, stock and reviews; finance: sales figures, reports and refunds). Settings, coupons and staff management need the owner or admin role. Payment keys live only in server environment variables and are never shown in the admin. Admin actions are written to the audit log.
- Inventory is reserved with atomic conditional updates, which prevents overselling. Every stock change is written to an append-only ledger with a reason and the person who made it. Returned items go back into sellable stock only when staff explicitly choose to restock them.
- Money is stored as integer paise; no floating-point values are used for amounts.
- Orders are marked paid only after the backend verifies Razorpay's signature or a signed webhook, never on the browser's word.
- Uploaded images are decoded and re-encoded with metadata stripped.
- Reviews require a delivered order and are never seeded or generated. Reviews and support messages are rate-limited and strip HTML.

## License

This project is open source under the [MIT License](LICENSE). The YAQUT name, logo, product photographs, and calligraphy artwork are not covered by the MIT License and remain the property of their respective owners.
