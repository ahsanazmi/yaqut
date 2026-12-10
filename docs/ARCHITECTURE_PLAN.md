# Calligraphy Marketplace — Architecture & Phase 1 Plan

Status: **DRAFT — awaiting approval**
Date: 2026-12-10

---

## 1. Repository & Environment Analysis

### 1.1 Existing repository

| Item | Finding |
|---|---|
| Project directory | `/home/ahsan/Ahsan_Project/calligraphy`: **empty** |
| Version control | Not a git repository |
| Existing code / infra | None. Greenfield build, so nothing will be overwritten |

### 1.2 Host environment

| Tool | Installed | Notes |
|---|---|---|
| Node.js | 20.19.4 | OK for current Next.js (needs ≥ 20.9) |
| npm | 9.2.0 (distro package, old) | Use **pnpm via corepack** for the frontend |
| Python | 3.13.7 | OK. Backend runs in a `python:3.13-slim` container for reproducibility |
| uv / poetry | Not installed | Recommend **uv** (fast, lockfile). Installed in the container, optional on the host |
| Docker / Compose | 29.4.3 / v5.1.3, daemon running, no sudo needed | ✅ |
| PostgreSQL (host) | 17.10, **running on 127.0.0.1:5432** | ⚠️ Port conflict. The containerised Postgres will be exposed on **5433** |
| Redis | Not installed on the host | Runs in Docker |
| Resources | 16 cores, 14 GiB RAM (**~4.5 GiB free**), 247 GB disk free | ⚠️ The full stack in Docker is tight. The dev profile lets the frontend run natively |

---

## 2. Your Three Priorities: How the Architecture Handles Them

### 2.1 Centralized inventory (no overselling across channels)

- **One source of truth:** an `inventory` row per **product variant** (every product has at least one, a "default variant"). Columns: `on_hand`, `reserved`, with `available = on_hand − reserved`, and DB `CHECK (reserved >= 0 AND reserved <= on_hand)`.
- **Atomic reservation, with no read-then-write race:**
  ```sql
  UPDATE inventory SET reserved = reserved + :qty, version = version + 1
  WHERE variant_id = :v AND (on_hand - reserved) >= :qty
  RETURNING variant_id;   -- 0 rows => out of stock, abort the transaction
  ```
  Multi-item checkouts reserve in **sorted variant_id order** to avoid deadlocks.
- **Reservation lifecycle** (`inventory_reservations`): `active → committed | released | expired`. A website checkout reserves when the order is placed, with a TTL of 15–20 min. Payment capture commits the reservation (`on_hand −= q, reserved −= q`). Payment failure or the TTL releases it.
- **Every channel uses the same reservation API.** A website order and an imported Amazon or Etsy order both call `InventoryService.reserve/commit`. The marketplace module never touches stock columns directly.
- **Append-only ledger** (`inventory_movements`) for every change, for audit and reconciliation.
- **Outbound sync:** any change in `available` writes an `inventory.changed` event to the **transactional outbox** in the same DB transaction. A worker coalesces the events per variant (a few seconds) and pushes `max(0, available − channel_buffer)` to every live external listing.
- **Inventory modes:** `tracked` (finite stock), `made_to_order` (no stock, lead time plus optional capacity cap), `unlimited` (digital calligraphy).
- **Honest limitation:** external marketplaces are *eventually consistent*. Between a sale on Etsy and our import of it there is a window, of seconds with push notifications or minutes with polling. For **one-of-a-kind artwork (qty = 1)** that window is the real oversell risk. Mitigations, configurable per seller and per listing:
  1. **Channel buffer:** if `available ≤ buffer`, publish 0 externally.
  2. **Exclusive mode for unique pieces:** a qty-1 item is listed on one external channel at a time, or on the website only.
  3. Push notifications where the marketplace offers them. Otherwise, the shortest polling interval the rate limits allow.
  4. **Conflict workflow:** if an imported order cannot be reserved, the system marks an `oversell_conflict`, alerts the seller and admin, and offers cancellation through the marketplace's own cancellation API.

### 2.2 Seller-wise order splitting

```
orders (1 per checkout, customer-facing, owns the payment)
  └── seller_orders (1 per seller, the fulfillment order with its own status, shipping, invoice and commission)
        └── order_items (lines, each linked to both order and seller_order)
```

- The customer sees **one order, one payment and one order number** (`CAL-2026-000123`). Each seller sees only their own **sub-order** (`CAL-2026-000123-A`), and the API scopes it by `seller_id` from the token.
- Each `seller_order` has its own state machine (§6.3), shipment(s), tracking, tax invoice (**the seller is the supplier under GST, so invoices are issued per seller**), commission and wallet credit.
- **Parent status is derived** from its children: `placed → partially_shipped → completed`, etc.
- **Shipping** is calculated per seller (each seller ships separately) and summed for the customer.
- **Coupons:** a platform coupon is allocated pro-rata across all lines. A seller coupon is allocated across that seller's lines only. All money is **integer paise**. The rounding remainder goes to the largest line, deterministically, so partial refunds always reconcile.
- **Refunds/returns** happen at item level (`order_items` → `refunds`, `return_requests`). Cancelling one seller's sub-order refunds only that portion of the payment.

### 2.3 Marketplace API compliance: build the framework first, activate per platform

(Your message was cut off after "activate each platform only when its API access is…". I've read it as "…approved and credentials are configured".)

- **Adapter pattern.** The core product and order modules know nothing about Amazon or Etsy. Each marketplace is an adapter implementing one interface, registered in a registry. A new marketplace means a new adapter folder plus a DB row, with **no core changes**.
- **Capability declaration.** Each adapter declares what it supports (`listings`, `inventory_push`, `price_push`, `order_pull`, `order_webhooks`, `ship_confirm`, `cancel`). The UI and scheduler only offer what is supported.
- **Activation gates (three layers):**
  1. `marketplaces.is_enabled`: the admin's global switch. It stays off until platform-level approval exists.
  2. `marketplace_accounts.status`: per seller, `pending_credentials → pending_approval → connected_sandbox → active`. It only reaches `active` after a successful live credential verification call.
  3. Environment flag `MARKETPLACE_LIVE_PUBLISHING=false` by default in non-production.
- **First release ships only the `sandbox` adapter**, a mock with realistic latency, errors and rate limits, for end-to-end testing. Real adapters are written only against official documentation once credentials exist. **Nothing pretends to publish.**

---

## 3. System Architecture

### 3.1 Style: modular monolith

One FastAPI application with strictly separated **domain modules**. It is simpler to build, deploy and keep transactionally consistent than microservices, and the modules can be split later if needed. Modules interact through **service interfaces and domain events**, never through each other's tables.

```mermaid
flowchart LR
  subgraph Clients
    B[Browser: storefront / seller / admin]
  end
  subgraph Edge
    P[Caddy reverse proxy<br/>TLS, /api → backend, / → frontend]
  end
  subgraph App
    FE[Next.js app<br/>SSR/ISR + client]
    API[FastAPI modular monolith]
    W[Celery workers]
    BEAT[Celery beat<br/>scheduled jobs]
  end
  subgraph Data
    PG[(PostgreSQL)]
    R[(Redis<br/>broker, cache, rate limits)]
    S3[(S3-compatible storage<br/>public: product images<br/>private: KYC docs)]
  end
  subgraph External
    RZP[Razorpay]
    MAIL[Resend / SMTP]
    MKT[Marketplace APIs<br/>via adapters]
    SHIP[Shipping providers<br/>via adapters]
  end
  B --> P --> FE
  P --> API
  FE -- server-side fetch --> API
  API --> PG
  API --> R
  API --> S3
  API -- outbox --> PG
  W --> PG
  W --> R
  W --> RZP
  W --> MAIL
  W --> MKT
  W --> SHIP
  RZP -- webhooks --> P
  BEAT --> R
```

**Same origin through the proxy** (`example.com` serves the frontend, `example.com/api` the backend). Auth cookies stay first-party and there's no CORS complexity.

### 3.2 Backend domain modules

| Module | Responsibility |
|---|---|
| `identity` | Users, roles, permissions, auth, tokens, Google OAuth |
| `customers` | Customer profiles, addresses |
| `sellers` | Onboarding, KYC documents, approval, stores, payout accounts |
| `catalog` | Categories, products, variants, options, images, customization fields, tags, search |
| `inventory` | Stock, reservations, movements, low-stock alerts |
| `cart` | Carts (guest + user, merged at login), wishlists |
| `promotions` | Coupons, redemptions, discount allocation |
| `orders` | Checkout quote, order creation and splitting, state machines, returns |
| `payments` | Razorpay orders, verification, webhooks, refunds |
| `ledger` | Commission rules, commission accrual, seller wallets, payouts, TCS/TDS lines |
| `shipping` | Rates, shipments, tracking events, provider adapters |
| `reviews` | Product and seller reviews, moderation, reports |
| `notifications` | In-app notifications, email/WhatsApp delivery, templates |
| `messaging` | Customer ↔ seller conversations |
| `cms` | Banners, featured placements, pages, FAQs, settings |
| `marketplace` | Adapters, accounts, mappings, listings, external orders, sync jobs and logs |
| `audit` | Audit log writer (used by all modules) |

### 3.3 Cross-cutting patterns

- **Transactional outbox:** domain events are written to `outbox_events` in the same transaction as the state change. A relay publishes them to Celery. No "DB committed but email or sync never queued" bugs.
- **Idempotency:**
  - `Idempotency-Key` header on order creation, payment verification and refunds (`idempotency_keys` table).
  - `webhook_events.event_id` unique for Razorpay webhooks.
  - Unique constraints on ledger entries (`wallet_id, type, source_id`) so a credit can never be applied twice.
- **External calls never run inside DB transactions.** Pattern: commit local intent, call the provider, record the result. A failure leaves a recoverable state that a scheduled job reconciles.
- **Money:** `BIGINT` paise plus a `currency` column. Never floats. Display formatting only in the UI.
- **Errors:** RFC 9457 `application/problem+json` with a stable `code` field.
- **Observability:**
  - Structured JSON logs with `request_id`, propagated to workers.
  - `/health` and `/ready` endpoints.
  - Sentry (optional) and Prometheus metrics later.

### 3.4 Frontend

- **One Next.js app (App Router, TypeScript)** with route groups `(storefront)`, `(auth)`, `seller/`, `admin/`. Route groups are code-split, so admin code is not shipped to shoppers. They share the design system, auth and API client.
- **Server state:** TanStack Query. **Client UI state:** Zustand, which is lighter than Redux and enough for cart drawer, filters and UI toggles.
- **Typed API client** generated from FastAPI's OpenAPI schema (`openapi-typescript`), so frontend and backend can't silently drift.
- **Storefront pages:**
  - Product, category and store pages: SSR/ISR for SEO, with JSON-LD `Product` schema, sitemaps and canonical URLs.
  - Cart, checkout and dashboards: client-rendered.
- **Design system:** Tailwind and shadcn/ui, re-themed rather than left at defaults.
  - Ivory/warm-white base, deep emerald primary, restrained gold accents.
  - A serif display face for headings and a clean sans for UI.
  - **Amiri / Noto Naskh Arabic / Noto Nastaliq Urdu** for Arabic and Urdu text in product titles and custom-text previews (RTL-aware inputs).
- **Route protection** in `middleware.ts` is a UX convenience only. **All authorization is enforced by the API.**

### 3.5 Authentication & authorization

- Passwords: **Argon2id**.
- **Access JWT** (15 min) and **refresh token** (30 days, opaque, stored hashed). The refresh token **rotates on every use with reuse detection**: reusing an old refresh token revokes the whole token family.
- Both are delivered as `HttpOnly; Secure; SameSite=Lax` cookies. **CSRF:** double-submit token header on state-changing requests.
- **RBAC:** `roles ↔ permissions` (for example `products:moderate`, `refunds:issue`, `payouts:approve`). FastAPI dependencies `require_permission(...)`. Admin sub-roles: `super_admin`, `admin`, `finance`, `catalog_moderator`, `support`.
- **Data isolation:** seller-scoped repositories always filter by the `seller_id` resolved from the token, never from request input. IDOR tests cover every seller and customer endpoint. Postgres Row-Level Security is an optional later hardening step.
- **Rate limiting:** Redis token bucket on login, register, password reset, checkout and review posting. A global limit at the proxy.

---

## 4. Database Design

Conventions:
- `UUID` primary keys, with human-readable numbers where people need them (orders, invoices, payouts).
- `created_at` / `updated_at` as `timestamptz`, and `deleted_at` soft delete on users and products.
- Money in `BIGINT` paise, rates in basis points (`*_bps`).
- Status columns are `VARCHAR` with `CHECK` constraints rather than native enums, which keeps Alembic migrations painless.
- Every FK is indexed, along with the hot query paths listed below.

### 4.1 Table inventory (≈ 60 tables)

The tables you listed are all included. Tables marked ➕ are additions the requirements need.

**Identity & access**
- `users`: email (citext, unique), phone, password_hash (nullable for Google-only), full_name, status, email_verified_at, last_login_at
- `roles`, `permissions`, `role_permissions`, ➕`user_roles`
- ➕`auth_identities`: Google login (provider, subject, unique)
- ➕`refresh_tokens`: token_hash, family_id, expires_at, revoked_at, replaced_by_id
- ➕`one_time_tokens`: email verification / password reset, hashed, single use, expiring

**Customers & sellers**
- `customer_profiles`: user_id PK, display name, avatar, marketing consent
- `seller_profiles`: user_id (unique), legal name, business type, PAN (encrypted plus last4), GSTIN, status `draft|submitted|under_review|approved|rejected|suspended`, rejection_reason, commission override, approved_by/at
- `seller_documents`: doc_type, **private** storage key, sha256, mime, size, status `pending|verified|rejected`, reviewer, notes
- ➕`seller_payout_accounts`: account holder, account number (**encrypted**) plus last4, IFSC, `razorpay_linked_account_id`, verification status
- `seller_stores`: slug (unique), name, description, logo, banner, policies, pickup_address_id, rating_avg/count (denormalised)
- `addresses`: user-owned, partial unique index for one default shipping and one default billing address per user

**Catalog**
- `categories`: self-referencing parent_id (max depth 3), slug unique, SEO fields, sort order. Seeded with your 12 categories as reference data in a migration.
- `products`:
  - seller_id, category_id, slug unique, title, sanitized description
  - `product_type physical|made_to_order|digital`
  - `status draft|pending_review|active|rejected|inactive|archived`, moderation_note
  - hsn_code, tax_rate_bps, script_style (Naskh, Thuluth, Diwani, Kufic, Nastaliq…), language, materials, lead_time_days, is_customizable, is_featured
  - rating/sales counters, `search_vector tsvector` (generated)
- `product_images`: product_id, optional variant_id, key, alt, dimensions, sort, one primary per product (partial unique)
- ➕`product_options` / ➕`product_option_values`: Size, Colour, Material, Frame type
- `product_variants`: sku (**unique per seller**), price_paise, compare_at_price_paise (shown as the discount), weight_g, length/width/height_mm, is_default
- ➕`variant_option_values`: variant ↔ option value
- ➕`product_customization_fields`: custom text, custom dimensions, select or image upload; required flag; max length; `price_delta_paise`; config (RTL, allowed scripts)
- ➕`tags`, ➕`product_tags`

**Inventory**
- `inventory`: variant_id PK, on_hand, reserved, safety_stock, low_stock_threshold, tracking_mode, version, with CHECKs
- ➕`inventory_reservations`: variant, qty, channel, source_type/id, status, expires_at
- ➕`inventory_movements`: append-only, delta_on_hand, delta_reserved, reason, channel, reference, actor

**Cart & wishlist**
- `carts`: user_id unique **or** guest_token_hash unique, coupon_id, expires_at
- `cart_items`: variant, qty > 0, customization JSONB plus hash, unique (cart, variant, customization_hash). **Prices are always re-read at checkout, never trusted from the cart.**
- `wishlists`, `wishlist_items`
- Recently viewed: localStorage for guests, synced to a small ➕`recently_viewed` table for logged-in users

**Orders**
- `orders`:
  - order_number (unique), customer_id
  - status, payment_method `razorpay|cod`, payment_status
  - subtotal / discount / shipping / tax / total (paise) with a `CHECK` on the arithmetic
  - address **snapshots** (JSONB), coupon_id, idempotency key
- ➕`seller_orders`:
  - order_id, seller_id (unique pair), sub_order_number, status, totals
  - commission_rate_bps **snapshot**, commission_paise, seller_net_paise
  - invoice_number, accepted/shipped/delivered timestamps
- `order_items`:
  - order_id, seller_order_id, variant, **snapshots** (title, SKU, image, unit price)
  - qty, allocated discount, tax, line total, customization JSONB, commission, item status
- ➕`order_status_history`: who changed what, when
- ➕`return_requests`: item, qty, reason, images, status, resolution `refund|replacement`

**Payments & finance**
- `payments`: razorpay_order_id (unique), razorpay_payment_id (unique), method, amount, status, signature_verified_at, sanitized provider response. **No card data, ever.**
- `refunds`: payment, seller_order, return_request, razorpay_refund_id (unique), amount, status, idempotency key
- ➕`webhook_events`: provider, event_id (unique), type, payload, signature_valid, processing status, attempts
- ➕`commission_rules`: scope `global|category|seller`, rate_bps, fixed fee, effective_from/to
- `commissions`: per order_item accrual, rate snapshot, amount, status `accrued|reversed`
- `seller_wallets`: pending / available / on_hold balances (a cache; the ledger is truth, and a nightly reconcile job checks it)
- `wallet_transactions`: **append-only**, signed amount, bucket `pending|available`, type `sale_credit|commission_debit|refund_debit|tcs_debit|tds_debit|shipping_fee_debit|payout_debit|adjustment`, unique (wallet, type, source)
- `payouts`, ➕`payout_items`: batch to wallet transactions, provider transfer ID, UTR, status

**Shipping**
- ➕`shipping_methods`, ➕`shipping_rate_rules`: platform default or seller override, weight slabs, free-above threshold. **Volumetric weight** = L×W×H/5000 matters for framed boards.
- `shipments`: seller_order, direction `forward|return`, provider, carrier, tracking number/URL, status, weight and dimensions
- ➕`shipment_events`: tracking timeline

**Reviews, moderation & messaging**
- `reviews`: product, order_item (**unique, so only verified purchases can review**), rating 1–5 CHECK, body, status `pending|published|rejected|hidden`, seller reply
- ➕`review_images`, ➕`seller_reviews` (per seller_order)
- ➕`content_reports`: reported reviews, products and sellers
- ➕`conversations`, ➕`messages`: platform messaging between customer and seller

**Promotions & CMS**
- `coupons`: code (citext unique), owner `platform|seller`, percent/fixed, cap, min order, total and per-user limits, validity window, scope
- ➕`coupon_redemptions`
- ➕`banners`, ➕`featured_placements`, ➕`cms_pages`, ➕`faqs`
- `website_settings`: key → JSONB, for non-secret config only. **Secrets live in environment variables or a secret manager, never in this table.**

**Notifications**
- `notifications`: in-app; user, type, title, body, data, read_at
- ➕`notification_deliveries`: email/WhatsApp attempts, provider message ID, status

**Marketplace integration**
- ➕`marketplaces`: code (`sandbox`, `amazon_in`, `flipkart`, `etsy`, `meesho`, `shopify`, `ebay`), adapter key, is_enabled, capabilities
- `marketplace_accounts`: seller, marketplace, external account ID, status, **encrypted credentials** plus key version, scopes, token expiry, settings (buffer stock, price rule)
- ➕`marketplace_category_mappings`: our category → external category/product type plus attribute schema (versioned)
- `marketplace_listings`: account, variant (unique pair), external_listing_id, external_sku, status `draft|validation_failed|queued|submitted|pending_review|live|inactive|error|delisted`, marketplace-specific attributes JSONB, price override/rule, last synced qty and price, content hash, last error
- `marketplace_orders`, ➕`marketplace_order_items`: imported external orders mapped to variants and inventory reservations. **Kept separate from `orders`, so the core order module stays untouched.** They appear in the seller's unified order view.
- ➕`marketplace_sync_jobs`: type, target, payload, status `queued|running|succeeded|failed|dead`, attempts, next_attempt_at (exponential backoff), idempotency key. **Admin and seller can retry these.**
- `marketplace_sync_logs`: request/response summaries (**secrets and PII redacted**), status code, error, duration. Partitioned by month once volume grows.

**Platform**
- ➕`outbox_events`, ➕`idempotency_keys`
- `audit_logs`: append-only, actor, action, entity, before/after, IP, request_id. The application DB role gets no UPDATE/DELETE on this table.

### 4.2 ER diagrams (core relationships)

```mermaid
erDiagram
  users ||--o{ user_roles : has
  roles ||--o{ user_roles : grants
  roles ||--o{ role_permissions : has
  permissions ||--o{ role_permissions : in
  users ||--o| customer_profiles : "customer"
  users ||--o| seller_profiles : "seller"
  users ||--o{ addresses : owns
  seller_profiles ||--o{ seller_documents : uploads
  seller_profiles ||--|| seller_stores : runs
  seller_profiles ||--o{ seller_payout_accounts : "paid to"
  seller_profiles ||--|| seller_wallets : has
```

```mermaid
erDiagram
  categories ||--o{ categories : parent
  categories ||--o{ products : classifies
  seller_profiles ||--o{ products : sells
  products ||--o{ product_images : has
  products ||--o{ product_options : has
  product_options ||--o{ product_option_values : has
  products ||--|{ product_variants : "has ≥1"
  product_variants ||--o{ variant_option_values : defined_by
  product_variants ||--|| inventory : stock
  product_variants ||--o{ inventory_reservations : reserved_by
  product_variants ||--o{ inventory_movements : history
  products ||--o{ product_customization_fields : offers
```

```mermaid
erDiagram
  users ||--o{ orders : places
  orders ||--|{ seller_orders : "split into"
  seller_profiles ||--o{ seller_orders : fulfils
  orders ||--|{ order_items : contains
  seller_orders ||--|{ order_items : contains
  product_variants ||--o{ order_items : sold_as
  orders ||--o{ payments : paid_by
  payments ||--o{ refunds : refunded_by
  seller_orders ||--o{ refunds : scoped_to
  order_items ||--o{ commissions : accrues
  seller_orders ||--o{ shipments : shipped_by
  shipments ||--o{ shipment_events : tracks
  order_items ||--o| reviews : "reviewed in"
  seller_wallets ||--o{ wallet_transactions : ledger
  payouts ||--o{ payout_items : includes
  wallet_transactions ||--o| payout_items : "paid in"
  coupons ||--o{ coupon_redemptions : used
  orders ||--o{ coupon_redemptions : applies
```

```mermaid
erDiagram
  marketplaces ||--o{ marketplace_accounts : "connected via"
  seller_profiles ||--o{ marketplace_accounts : owns
  marketplaces ||--o{ marketplace_category_mappings : maps
  categories ||--o{ marketplace_category_mappings : mapped
  marketplace_accounts ||--o{ marketplace_listings : publishes
  product_variants ||--o{ marketplace_listings : "listed as"
  marketplace_accounts ||--o{ marketplace_orders : imports
  marketplace_orders ||--|{ marketplace_order_items : contains
  marketplace_order_items }o--|| product_variants : "maps to"
  marketplace_accounts ||--o{ marketplace_sync_jobs : runs
  marketplace_sync_jobs ||--o{ marketplace_sync_logs : logs
```

The full column-level schema (DBML plus a generated ERD image) is a Phase 1 deliverable. See §9.

### 4.3 Key indexes

- `products (status, category_id, published_at DESC)`, `products (seller_id, status)`, GIN on `search_vector`, GIN trigram on `title` (pg_trgm, which also helps Arabic/Urdu substring search)
- `seller_orders (seller_id, status, created_at DESC)`, `orders (customer_id, created_at DESC)`
- `inventory_reservations (status, expires_at)` for the expiry sweeper
- `marketplace_sync_jobs (status, next_attempt_at)`, `outbox_events (published_at) WHERE published_at IS NULL`
- `notifications (user_id, read_at, created_at DESC)`

---

## 5. Key Flows

### 5.1 Checkout and payment (Razorpay)

```mermaid
sequenceDiagram
  participant C as Customer (browser)
  participant API as FastAPI
  participant DB as PostgreSQL
  participant RZ as Razorpay
  C->>API: POST /checkout/quote (cart, address, coupon)
  API->>DB: re-price, check stock, shipping per seller, allocate discount
  API-->>C: quote (per-seller breakdown, total)
  C->>API: POST /orders (Idempotency-Key)
  API->>DB: TX: order + seller_orders + items + reserve inventory (TTL) + outbox
  API->>RZ: create Razorpay order (outside TX)
  API-->>C: razorpay_order_id
  C->>RZ: Razorpay Checkout (card/UPI/netbanking)
  RZ-->>C: payment_id + signature
  C->>API: POST /payments/verify
  API->>API: HMAC-SHA256 verify (constant-time)
  API->>DB: TX: payment captured, commit reservations, order placed, seller_orders awaiting_acceptance, commission + pending wallet credits, outbox(notify)
  RZ-->>API: webhook payment.captured / order.paid
  API->>DB: dedupe by event_id, same idempotent handler (no-op if done)
```

Edge cases handled explicitly:
- **Payment captured after the reservation expired:** try to re-reserve. If stock is gone, **auto-refund** and notify.
- **Browser closed after paying:** the webhook completes the order.
- **Verify and webhook arriving concurrently:** row lock on the payment plus state guard, so exactly one transition happens.
- **COD (if enabled):** the reservation is committed when the order is placed. The seller is credited only after delivery and cash reconciliation.

### 5.2 Money flow

1. Payment captured: each seller_order gets a `sale_credit` to the **pending** bucket, minus commission, fees and TCS/TDS lines.
2. Delivered and the return window (configurable, e.g. 7 days) has passed: pending moves to **available**.
3. Payout run (scheduled, admin-approved): **Razorpay Route** transfer to the seller's linked account (recommended, see Decision D2), or RazorpayX/manual. The `payout_debit` is recorded with its UTR.
4. Refund after payout: a negative balance is carried forward and recovered from future earnings.

### 5.3 Marketplace sync

```mermaid
flowchart LR
  A[Any stock change<br/>web sale / external sale /<br/>seller edit / return] -->|same TX| O[(outbox: inventory.changed)]
  O --> D[Debounce per variant]
  D --> J[Create sync jobs<br/>per live listing]
  J --> AD[Adapter.update_inventory]
  AD -->|ok| L[Listing synced, log]
  AD -->|error| RT{retryable?}
  RT -->|yes| BO[Backoff retry] --> AD
  RT -->|no / max attempts| DEAD[dead + alert<br/>manual retry in UI]
  X[Marketplace order<br/>webhook or poll] --> IMP[Import + map to variant]
  IMP --> RES[InventoryService.reserve/commit]
  RES -->|insufficient| CF[oversell_conflict → alert seller]
```

**Adapter interface (sketch):**
```python
class MarketplaceAdapter(Protocol):
    code: str
    capabilities: set[Capability]
    async def verify_credentials(self, account) -> VerificationResult
    async def get_attribute_schema(self, external_category) -> AttributeSchema
    def validate_listing(self, listing, schema) -> list[ValidationError]
    async def publish_listing(self, listing) -> ExternalListingRef
    async def update_inventory(self, listing, quantity: int) -> None
    async def update_price(self, listing, price: Money) -> None
    async def delist(self, listing) -> None
    async def fetch_orders(self, account, since) -> list[ExternalOrder]
    async def acknowledge_order(self, order) -> None
    async def confirm_shipment(self, order, tracking) -> None
```
Each adapter also carries per-marketplace rate limiting (a Redis token bucket) and error classification (`retryable`, `auth_expired`, `validation`, `fatal`).

### 5.4 Marketplace access requirements (preliminary; verify against official docs before each activation)

| Marketplace | Official route | What's needed before activation | Notes / risks |
|---|---|---|---|
| **Amazon (amazon.in)** | Selling Partner API (Listings Items, Product Type Definitions, Orders, Notifications, Feeds) | Each seller needs an Amazon **Professional** seller account. The platform needs **SP-API developer registration**. A multi-seller app needs **public developer** vetting and seller OAuth authorization. **Restricted roles** (buyer PII and addresses) need extra approval and Data Protection Policy compliance. | Strict PII storage rules. Some categories need approval. Category attribute schemas come from the Product Type Definitions API. |
| **Flipkart** | Flipkart Marketplace Seller APIs | A Flipkart seller account per seller, plus API app credentials from Flipkart's seller API program. Third-party aggregators may need a partner agreement. | Access terms are less public. **Confirm with Flipkart before building.** |
| **Etsy** | Etsy Open API v3 (OAuth 2.0 + PKCE) | Etsy developer app registration and approval for commercial access, plus each seller's Etsy shop OAuth consent. | Etsy's handmade policy fits calligraphy, but sellers must comply with its "made by" and production-partner disclosure rules. International shipping profiles apply. |
| **Meesho** | **No publicly documented seller API identified** | A partnership or approved integrator agreement with Meesho. | **Likely not integrable via API at first.** Fallback: a catalog export in Meesho's bulk-upload format, which is honest manual publishing rather than simulated publishing. |
| **Shopify** | Admin GraphQL API + webhooks | Each seller's **own Shopify store**. A custom app per store, or a public app that goes through Shopify app review. Scopes: products, inventory, orders. | Shopify is a store platform, not a marketplace. This syncs the seller's own Shopify storefront. |
| **eBay** | Sell APIs (Inventory, Fulfillment, Account) | An eBay developer account, seller OAuth user tokens, and business policies (payment, return, shipping) set up on the seller account. | **eBay.in closed in 2017**, so for Indian sellers this means **cross-border export**: international shipping, customs and foreign-currency payouts. |

---

## 6. State Machines

### 6.1 Seller onboarding
`draft → submitted → under_review → approved | rejected(→ draft, resubmit)`; `approved ↔ suspended`. Only `approved` sellers can publish products or receive orders.

### 6.2 Product
`draft → pending_review → active | rejected(→ draft)`; `active ↔ inactive`; `* → archived`. Moderation can be configured as automatic approval for trusted sellers.

### 6.3 Seller order (fulfilment)
```
pending_payment → awaiting_acceptance → accepted → processing → ready_to_ship → shipped → delivered
                         ↘ rejected (auto-refund)       ↘ cancelled (before shipping, refund)
delivered → return_requested → return_approved → return_in_transit → returned → refunded
```
Each transition is guarded by role (customer, seller or admin) and logged in `order_status_history`.

---

## 7. Folder Structure

```
calligraphy/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/            # config, db, security, crypto, logging, errors, storage, rate_limit
│   │   ├── api/             # deps.py, v1 router aggregation
│   │   ├── modules/
│   │   │   ├── identity/    # models.py schemas.py repository.py service.py router.py
│   │   │   ├── customers/ sellers/ catalog/ inventory/ cart/ promotions/
│   │   │   ├── orders/ payments/ ledger/ shipping/ reviews/
│   │   │   ├── notifications/ messaging/ cms/ audit/
│   │   │   └── marketplace/
│   │   │       ├── service.py registry.py jobs.py
│   │   │       └── adapters/  base.py  sandbox/  amazon/  etsy/  ...
│   │   ├── events/          # outbox writer + relay + handlers
│   │   └── workers/         # celery_app.py, beat schedule, task modules
│   ├── alembic/
│   ├── tests/               # unit/ api/ integration/ (testcontainers Postgres)
│   ├── pyproject.toml  uv.lock  Dockerfile
├── frontend/
│   ├── src/
│   │   ├── app/
│   │   │   ├── (storefront)/  page.tsx  c/[slug]  p/[slug]  s/[store]  search  cart  checkout  account/
│   │   │   ├── (auth)/        login register verify-email forgot-password reset-password
│   │   │   ├── seller/        onboarding dashboard products orders finance store marketplaces messages
│   │   │   └── admin/         dashboard sellers customers products orders finance cms settings audit marketplaces
│   │   ├── components/        ui/ (shadcn) commerce/ seller/ admin/ layout/
│   │   ├── lib/               api/ (generated types + client) auth/ money.ts utils.ts
│   │   ├── stores/            # zustand
│   │   └── middleware.ts
│   ├── package.json  Dockerfile
├── infra/
│   ├── caddy/Caddyfile
│   └── scripts/             # backup, restore, seed-dev
├── docs/                    # architecture, ADRs, API conventions, progress
├── docker-compose.yml       # postgres:5433, redis, minio, mailpit, backend, worker, beat, frontend
├── docker-compose.prod.yml
├── .env.example
├── .github/workflows/ci.yml
└── README.md
```

---

## 8. Roadmap (recommended adjustment to your phase order)

**Why change it:** with *no hardcoded dummy data*, the storefront has nothing to show until sellers can create products. Payments also belong with checkout, not three phases later. The order below delivers a working end-to-end slice sooner. Testing runs **in every phase**, and Phase 11 becomes hardening.

| # | Phase | Main deliverables | Exit criteria | Size |
|---|---|---|---|---|
| 1 | Architecture | This plan, ADRs, full DBML schema, API conventions, git init | You approve the architecture | S |
| 2 | Setup | Monorepo, Docker Compose (Postgres 5433, Redis, MinIO, Mailpit), FastAPI and Next.js skeletons, config, logging, CI, generated API client | `docker compose up` gives a healthy stack and green CI | S |
| 3 | Auth & RBAC | Register/login, email verification, reset, refresh rotation, roles/permissions, Google OAuth (optional), audit log, rate limits | Role-access test matrix passes | M |
| 4 | Seller onboarding & catalog | Seller application and KYC upload, admin approval (minimal admin), store setup, product CRUD with variants, images, customization and inventory | An approved seller publishes a real product | L |
| 5 | Storefront | Homepage sections, categories, search and filters, product detail, store page, wishlist, cart (guest + merge), recently viewed | A customer can find and cart a real product | L |
| 6 | Checkout, orders & payments | Quote, order splitting, inventory reservations, Razorpay test mode, verify, webhooks, COD flag, commissions, wallet ledger, order emails | A multi-seller order is paid in test mode, split correctly and reconciled | L |
| 7 | Fulfilment & shipping | Seller order queue, accept/reject, shipments, tracking, returns, refunds, shipping rates, provider adapter interface (manual first) | Full lifecycle through to refund works | M |
| 8 | Admin & finance | Full admin dashboard, moderation, customers, orders, commission rules, payouts, reports, CSV/XLSX export, CMS, coupons, settings | Admin can run the marketplace without DB access | L |
| 9 | Marketplace framework | Adapter registry, accounts and encrypted credentials, mappings, listings, sync jobs and logs, retry UI, **sandbox adapter**, inventory sync and conflict handling | Sandbox end-to-end sync passes, including failure and retry | L |
| 10 | Reviews, messaging & notifications | Reviews with images and moderation, seller ratings, reports, in-app notification centre, email templates, messaging | Notifications fire for every event in §10 of your brief | M |
| 11 | Hardening | Playwright E2E, security review (OWASP ASVS checklist), load test on checkout/inventory, accessibility audit | No high-severity issues open | M |
| 12 | Deployment | Production compose or managed hosting, migrations in the pipeline, TLS, backups (PITR), monitoring, runbook | Production smoke test passes | M |

Real marketplace adapters are added after Phase 9, **one at a time, only when that platform's credentials and approvals exist.**

---

## 9. Phase 1 Implementation Plan (what I will do once you approve)

1. `git init`, `.gitignore` (Python, Node, env files, uploads), `.editorconfig`, initial README.
2. Split this plan into maintained docs:
   - `docs/ARCHITECTURE.md`: system design (§2–§7)
   - `docs/DATABASE.md` + `docs/schema.dbml`: **full column-level schema** with every constraint and index, plus a rendered ERD
   - `docs/adr/`: Architecture Decision Records:
     - modular monolith
     - money as paise
     - order splitting model
     - inventory reservation model
     - outbox pattern
     - auth cookies + CSRF
     - marketplace adapter pattern
     - payout approach
     - storage choice
   - `docs/API_CONVENTIONS.md`: `/api/v1`, problem+json errors, cursor pagination, idempotency header, auth and CSRF, naming
   - `docs/MARKETPLACE_INTEGRATIONS.md`: access-requirements matrix (§5.4), verified against current official docs
   - `docs/SECURITY.md`: threat model and controls checklist
   - `docs/ROADMAP.md` + `docs/PROGRESS.md`: phase tracker with exit criteria
3. Initial commit. Then a short review checkpoint with you before Phase 2 setup begins.

Phase 1 writes no application code.

---

## 10. Technical Risks

| # | Risk | Impact | Mitigation |
|---|---|---|---|
| R1 | **Marketplace API access is gated** (Amazon developer vetting and PII roles, Flipkart partner terms, Meesho has no public API, Etsy app approval) | High: schedule | Framework plus sandbox first. Activate per platform. CSV export fallback. Start approval applications early, since they take weeks. |
| R2 | **Cross-channel oversell of unique artwork** | High: customer trust | Atomic reservations, buffers, exclusive mode for qty-1 items, fast push, conflict workflow (§2.1) |
| R3 | **Payment aggregation regulation (RBI PA guidelines).** Holding sellers' money in the platform's own account and paying out later can count as payment aggregation. | High: legal | Use **Razorpay Route** (linked accounts, transfers held until delivery) so settlement flows through a licensed PA. Get legal confirmation. |
| R4 | **GST e-commerce operator duties**: TCS collection under GST, TDS under Income Tax §194-O, seller GST registration rules, per-seller invoicing | High: legal/finance | Ledger supports TCS/TDS lines with configurable rates. Invoices per seller_order. **Confirm rates and obligations with a CA.** |
| R5 | Razorpay race conditions (verify vs webhook, late capture) | Medium | Idempotent handler, row locks, auto-refund path, reconciliation job against the Razorpay API |
| R6 | Rounding errors in coupon allocation and partial refunds | Medium | Integer paise, deterministic allocation, property-based tests |
| R7 | **Shipping large, fragile framed boards**: volumetric weight, breakage, costly returns | Medium | Dimensions are mandatory for physical products, volumetric pricing, packaging guidelines for sellers, non-returnable flag for custom items |
| R8 | **Accuracy of custom Arabic/Urdu and Quranic text**: errors are costly and sensitive | Medium | RTL-aware inputs, the right fonts, and an optional **proof-approval step** (seller uploads a proof, customer approves) before production |
| R9 | Artwork copyright and religious-content sensitivity | Medium | Seller originality declaration, report-listing flow, moderation queue |
| R10 | IDOR / data-isolation bugs across roles | High | Seller-scoped repositories, automated access-matrix tests on every endpoint, security review in Phase 11 |
| R11 | PII and data protection (India DPDP Act 2023, Amazon PII rules) | Medium | Field-level encryption (PAN, bank account), private KYC bucket with short-lived signed URLs, retention policy, account deletion flow |
| R12 | Arabic/Urdu search quality in Postgres full-text search | Low–Med | pg_trgm and `simple` dictionary now. Search behind an interface so Meilisearch/OpenSearch can be added later. |
| R13 | Scope size: this is a large product | High: timeline | Strict phase gates, vertical slices, defer optional features (Google login, WhatsApp, proof approval) |
| R14 | Local machine: ~4.5 GiB free RAM, port 5432 taken | Low | Postgres on 5433, slim images, frontend can run natively in dev |

---

## 11. Decisions Needed From You

| # | Decision | My recommendation |
|---|---|---|
| D1 | Adopt the reordered roadmap (§8)? | **Yes** |
| D2 | Seller payouts: **Razorpay Route** (needs Route activation, and each seller completes linked-account KYC) vs collect-then-pay via RazorpayX/manual | **Route** (R3) |
| D3 | Image storage: S3-compatible (MinIO in dev, Cloudflare R2/AWS S3 in prod) vs Cloudinary | **S3-compatible** behind a storage interface. KYC docs always in a private bucket. |
| D4 | One Next.js app with route groups vs three separate apps | **One app** |
| D5 | Launch market: India-only, INR, for v1? | **Yes**. Multi-currency only if eBay/Etsy export becomes a priority. |
| D6 | UI language: English UI with full Arabic/Urdu support in product content, and a full Urdu/RTL UI later? | **Yes** |
| D7 | Require GSTIN from all sellers, or allow non-GST individual artists with limits? | Needs your/CA input (R4) |
| D8 | Product moderation: every product reviewed by admin, or auto-approve for verified sellers? | Review all at first, auto-approve trusted sellers later |
