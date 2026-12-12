# YAQUT — Phase 0: Audit and Implementation Plan

Status: **proposal awaiting owner approval**. Nothing described here has been implemented yet.

YAQUT is a single-owner, inventory-based D2C brand. YAQUT owns its stock and sells directly to customers. Suppliers only supply products to YAQUT. That rule overrides everything in this plan.

---

## 1. Repository audit

### 1.1 What exists today

The repository (`main`, last commit `1171140`) contains a **multi-vendor calligraphy marketplace** built over ten phases.

| Layer | Implementation |
|---|---|
| Frontend | Next.js 16 (App Router, `cacheComponents`), TypeScript, Tailwind v4, shadcn/ui (base-ui), TanStack Query. 61 routes across the storefront, account, seller centre and admin. |
| Backend | FastAPI modular monolith: 19 modules, about 15k lines. Async SQLAlchemy 2, Pydantic v2, Alembic migrations 0001–0009, RFC 9457 error responses, OpenAPI at `/api/v1/docs`. |
| Database | PostgreSQL 17, about 70 tables. Money is stored as **integer paise** (`BIGINT`), never as floats. |
| Jobs | Celery worker + beat on Redis, a transactional outbox, idempotent handlers. |
| Auth | Argon2id passwords; 15-minute JWT access tokens plus rotating refresh tokens with reuse detection; HttpOnly cookies with CSRF double-submit; permission-based RBAC; email verification; Redis rate limits; audit log. |
| Integrations | Razorpay (orders, signature checks, webhooks, refunds) tested against an in-process fake only. S3 storage tested with SeaweedFS. SMTP tested with Mailpit; Resend code present but untested. Manual courier entry. Marketplace sandbox adapter. |
| Tests | 95 backend API tests against real Postgres. CI runs ruff, pytest, eslint, tsc and `next build`. |
| Docs | README, `docs/ARCHITECTURE_PLAN.md`, `docs/PROGRESS.md`. |
| Dev data | `python -m app.cli seed-demo` creates **marketplace** demo data (artists, stores). It must be rewritten for YAQUT. |

### 1.2 Module-by-module verdict

**Keep** means it works as-is. **Adapt** means reuse it with changes. **Remove** means it conflicts with the YAQUT model.

| Module | Lines | Verdict | Notes |
|---|---|---|---|
| identity (auth, users, roles) | 778 | **Keep** | Change the roles: drop `seller`, add `fulfilment_staff` (restricted). |
| platform (runtime settings) | 168 | **Adapt** | Becomes `business_settings`: warehouse address, legal details (placeholders), COD, shipping fallback, tax, return policy. |
| catalog | 1,723 | **Adapt** | Remove `seller_id`. Products are created by the admin. Add cost fields, care instructions, a stock-visibility flag and SEO fields (partly present). |
| inventory | 427 | **Keep + extend** | The atomic reservation engine and the append-only movement ledger already prevent overselling. Add `damaged` quantity, locations, receiving, stock counts and new movement reasons. |
| cart | 482 | **Keep** | Guest carts already work. Remove per-seller grouping. |
| orders (checkout, orders, returns) | 2,750 | **Adapt (largest change)** | Every order is currently split into seller sub-orders (`seller_orders`). Collapse that into one order with one or more **shipments**. Rewrite the status machine to the YAQUT lifecycle. Remove commission, TCS/TDS and per-seller shipping. Add guest checkout and replacement orders. |
| payments | 615 | **Keep** | Razorpay flow is complete. It still has to be verified against Razorpay **test mode** with real keys. |
| shipping | 109 | **Extend** | A `ShippingProvider` interface already exists with a manual provider. Add Shiprocket, serviceability, labels, tracking events and webhooks. |
| promotions (coupons) | 199 | **Adapt** | Remove seller-owned coupons. Add customer-specific and product restrictions. |
| reviews | 893 | **Adapt** | Verified purchase, moderation and photos stay. "Seller reply" becomes "YAQUT reply". |
| messaging | 392 | **Adapt** | Becomes **customer support**: customer ↔ YAQUT threads, optionally linked to an order. |
| notifications | 338 | **Keep** | Change the email templates to YAQUT branding. |
| cms | 373 | **Keep** | Add the required pages: care guide, customisation policy, contact. |
| admin | 1,723 | **Adapt** | Remove the seller queues and payouts. Dashboard becomes gross/net sales, contribution, stock and purchases. Reports are rewritten. |
| customers | 166 | **Keep** | Addresses and wishlist. Add move-to-cart. |
| **sellers** | 1,005 | **Remove** | Seller applications, KYC, stores, payout accounts, commission overrides. |
| **ledger** | 482 | **Remove** | Seller wallet, commission, TCS/TDS, payouts. |
| **marketplace** | 2,048 | **Decision needed** | Multi-vendor listing is gone, but YAQUT *could* later sell its own stock on Amazon/Etsy through this framework. Recommendation: **disable and archive**; revisit after launch. |

### 1.3 Conflicts with the YAQUT business rules

Each item below must be removed or disabled.

1. Seller registration (`/sell`, `/seller/onboarding`), seller roles, seller KYC.
2. The whole seller centre (`/seller/*`, 14 routes).
3. Artist storefronts (`/artists`, `/artists/[slug]`) and "Message the artist".
4. Commission rules, commission calculation, seller wallet, payouts, TCS/TDS.
5. Order splitting by seller (`seller_orders`, the `CAL-…-A/B` numbers).
6. `seller_id` on products, variants, reviews, coupons and conversations: 230 references in 31 backend files.
7. Admin seller management (`/admin/sellers`) and the commission/payout parts of `/admin/finance`.
8. Branding: the name "Calligraphy Marketplace" and the emerald/ivory theme, which change to YAQUT burgundy/ivory/charcoal/gold.
9. The marketplace demo seed (artists and stores).

### 1.4 Missing functionality

| Area | Missing |
|---|---|
| Suppliers & purchasing | Suppliers, documents, purchase orders, receiving (with damaged/missing), supplier invoices, supplier payments, outstanding balances |
| Inventory | `damaged` quantity, stock locations, batch/purchase references, stock counts, reorder alerts on the dashboard, landed cost |
| Costing | Unit cost, packaging, outbound shipping estimate, gateway %, marketing allocation, return reserve, contribution calculator, cost snapshot on each sale (COGS) |
| Orders | Single-owner status machine (confirmed → processing → packed → ready → shipped → out for delivery → delivered), packing workflow (checklist, packed weight and dimensions, parcel photo), guest checkout, replacements |
| Shipping | Shiprocket provider, PIN serviceability, rates, AWB, labels, pickups, tracking events, webhooks, return shipments |
| Returns | Pickup, inspection outcome (resell / damaged / scrap), replacement order |
| Storefront | YAQUT brand, brand story, why-YAQUT section, best sellers, newsletter signup (double opt-in), care instructions, contact page |
| Reports | Inventory valuation, contribution by product, slow-moving stock, supplier purchases, shipping expenses, settlements, return/damage rates |
| Staff | Restricted fulfilment role: assigned orders, pick/pack, stock counts, basic support |

---

## 2. Proposed architecture

**Recommendation: refactor this repository in place, on a new branch.** Do not start over.

- Tag the current state as `marketplace-v1`, so the marketplace version stays recoverable.
- Do the YAQUT work on the branch `yaqut` and merge it to `main` once Phase 1 is done.
- About 70% of the platform carries over: auth, security, the inventory engine, cart, checkout, Razorpay, returns, reviews, CMS, notifications, audit, tests, CI and Docker.
- The dev database only holds demo data, so destructive migrations are safe now. All schema changes are still written as new Alembic migrations (0010 onward); existing migrations are never edited.

```
                  ┌──────────── Next.js (storefront + /admin) ────────────┐
Browser ──HTTPS──▶│  same origin; /api/* proxied to FastAPI               │
                  └───────────────────────────┬───────────────────────────┘
                                              ▼
              FastAPI modular monolith  (/api/v1, public | account | admin)
   identity · catalog · inventory · suppliers · purchasing · cart · checkout
   orders · fulfilment · shipping(provider) · payments · returns · support
   reviews · promotions · cms · notifications · reports · settings · audit
                  │                    │                       │
             PostgreSQL           Redis (rate limits,      S3-compatible
         (single source of        Celery broker)           (product images,
          truth, ledgers)              │                    supplier docs: private)
                                Celery worker + beat
                    outbox relay · reservation expiry · unpaid-order expiry
                    refund retry · tracking sync · low-stock digest
                                       │
                     Razorpay · Shiprocket (or manual) · Resend/SMTP
```

**API separation** (follows your §24, under one `/api/v1` prefix):

- **Public:** `/products`, `/categories`, `/pages`, `/cart`, `/checkout`.
- **Customer:** `/account/*`, `/orders`.
- **Admin:** `/admin/*` (products, inventory, suppliers, purchase-orders, orders, shipments, returns, refunds, reports, settings).
- **Webhooks:** `/payments/razorpay/webhook`, `/shipping/shiprocket/webhook`.

Every admin route checks a specific permission, and the restricted staff role only gets the fulfilment, stock-count and support permissions.

---

## 3. Database schema design

### 3.1 Money

The spec asks for decimal money fields. The existing system stores **integer paise** (`BIGINT`) and rates in basis points. This is exact, never floating point, and already used everywhere, so I recommend keeping it: it meets the intent of "never use floats". API responses keep returning paise; the UI formats rupees.

### 3.2 Removed

| Removed | Replacement |
|---|---|
| `seller_profiles`, `seller_stores`, `seller_documents`, `seller_payout_accounts` | — |
| `commission_rules`, seller ledger and wallet tables, `payouts` | — |
| `marketplace_*` (9 tables) | Archived in the `marketplace-v1` tag; can come back as "sales channels" later |
| `seller_id` columns on products, product_variants, reviews, coupons, conversations, returns | — |
| Commission, TCS and TDS columns on orders | — |

### 3.3 Reshaped

| Today | YAQUT |
|---|---|
| `orders` + `seller_orders` (one per seller) | `orders` (one lifecycle) + `shipments` (one or more parcels per order). `seller_orders` is migrated into `shipments` and its seller columns dropped. |
| `seller_order_status_history` | `order_status_history` (order-level) + `shipment_tracking_events` (courier-level) |
| `conversations` (customer ↔ seller) | `support_threads` (customer ↔ YAQUT, optional order link, assignee, status) |
| `platform_settings` | `business_settings` (same key/JSON design; new sections) |
| `inventory` (on_hand, reserved) | adds `damaged`, `location_id`, `reorder_threshold`. Available = on_hand − reserved − damaged, as your spec defines it. |
| `inventory_movements` | adds reasons `purchase_received`, `damaged`, `return_resell`, `return_damaged`, `stock_count`, `correction`. Every row already stores actor, reference, reason, before/after and timestamp; it is never updated in place. |
| `order_items` | already snapshots title, SKU, variant, unit price, tax and discount. Adds `unit_cost_paise` (cost of goods at sale time) for contribution reports. |
| `returns` | adds pickup shipment, inspection outcome per item (`resell` / `damaged` / `scrap`) and `replacement_order_id` |

### 3.4 New tables

```
suppliers                (id, name, business_name, contact_person, phone, email, address jsonb,
                          gstin, payment_terms, notes, status, created/updated)
supplier_documents       (id, supplier_id→, kind, storage_key[private], filename, sha256, uploaded_by)
inventory_locations      (id, code, name, address jsonb, is_default)    -- seeded: "Aligarh warehouse"
purchase_orders          (id, number PO-YYYY-NNNN, supplier_id→, status[draft|submitted|confirmed|
                          partially_received|received|cancelled], ordered_at, expected_at,
                          subtotal, tax, shipping_cost, other_cost, total  (paise), notes, created_by)
purchase_order_items     (id, po_id→, variant_id→, qty_ordered, qty_received, qty_damaged,
                          qty_missing, unit_cost_paise, tax_rate_bps, landed_unit_cost_paise)
goods_receipts           (id, po_id→, received_at, received_by, location_id→, reference/batch, notes)
goods_receipt_items      (id, receipt_id→, po_item_id→, qty_received, qty_damaged, qty_missing)
supplier_invoices        (id, supplier_id→, po_id→?, invoice_number, invoice_date, due_date,
                          amount, tax, storage_key, status[unpaid|partially_paid|paid])
supplier_payments        (id, supplier_id→, invoice_id→?, amount, paid_at, method, reference, notes)
product_costs            (variant_id PK→, avg_unit_cost_paise, packaging_cost_paise,
                          outbound_shipping_estimate_paise, marketing_allocation_paise,
                          return_reserve_bps, updated_at)     -- gateway % comes from settings
shipment_tracking_events (id, shipment_id→, provider, status, location, description,
                          occurred_at, raw jsonb, dedupe_key UNIQUE)
shipping_webhook_events  (id, provider, event_id UNIQUE, payload, received_at, processed_at)
packing_records          (shipment_id PK→, checklist jsonb, inspected, packed_weight_g,
                          length/width/height_mm, package_type, parcel_photo_key, packed_by, packed_at)
newsletter_subscribers   (id, email UNIQUE, status[pending|confirmed|unsubscribed], token, consent_at)
```

**Costing method:** use a weighted-average cost per variant, recalculated when stock is received. Landed cost = unit price + a share of the PO's shipping and other costs, split by value. GST is held separately: recoverable input tax is **excluded** from landed cost, so it is never counted twice. FIFO lots are not needed at this scale; the receipt reference on each movement keeps the batch trail.

**Already present and reused:** users, roles, permissions, addresses, categories (reseeded with your 7), products, product_images, product_variants, stock_reservations, payments, payment webhook events (deduplicated), refunds, coupons, coupon_redemptions, wishlists, reviews (+ images, votes, reports), notifications, outbox, audit_logs, CMS tables.

---

## 4. Phase-by-phase checklist

Status key: **[R]** reuse, **[A]** adapt existing code, **[N]** new.

| Phase | Work | Tests added or updated |
|---|---|---|
| **1 Storefront + marketplace removal** | Tag `marketplace-v1`, branch `yaqut`. **[A]** Migration 0010 drops the seller, ledger and marketplace tables and `seller_id` columns, and turns seller_orders into shipments. Remove the seller centre, artist pages and `/sell`. **[A]** Rebrand: YAQUT name, logo slot, burgundy/ivory/charcoal/muted-gold theme. **[A]** Homepage (hero, featured, new arrivals, best sellers, categories, brand story, why YAQUT, real reviews only, newsletter), shop, category, product page (SKU, material, dimensions, weight, care, shipping info, return eligibility, customisation). Reseed the 7 categories. | storefront, catalogue, "no seller routes exist" |
| **2 Accounts** | **[R]** register/login/profile/addresses/password. **[A]** Wishlist move-to-cart. **[N]** Guest checkout identity (email + signed order-access link), if you approve it. | auth, access-control |
| **3 Admin products & settings** | **[A]** Move the product editor from the seller centre into `/admin/products` (variants, images, SEO, publish, archive, stock visibility). **[N]** Cost fields + contribution calculator. **[A]** Business settings (warehouse, legal placeholders, COD, tax, shipping fallback, return policy). **[A]** Staff role `fulfilment_staff`. | product CRUD, permissions |
| **4 Suppliers & purchasing** | **[N]** Suppliers (+ private documents), purchase orders, submit/confirm/cancel, supplier invoices, supplier payments, outstanding balance per supplier. | supplier CRUD, PO state machine, balances |
| **5 Inventory engine** | **[A]** `damaged`, locations, new movement reasons. **[N]** Receiving (partial receipts, damaged/missing, landed cost), stock counts and adjustments with reasons, low-stock dashboard. **[R]** Atomic reservations, expiry, no negative stock. | receiving, concurrency (10-way race), no-negative, ledger completeness |
| **6 Cart & checkout** | **[A]** Single-seller quote: shipping from the Aligarh warehouse via provider rates or an explicitly configured fallback; tax from configured rules; COD switch and limit; coupons with customer/product restrictions. **[R]** Server-side repricing and idempotent placement. | checkout, coupons, stock validation |
| **7 Razorpay** | **[R]** Built. **[N]** Verify in **Razorpay test mode** with your test keys and a public webhook URL; reconciliation report. Live mode **only after your written approval**. | existing 20 checkout/payment tests + test-mode run |
| **8 Orders & fulfilment** | **[A]** YAQUT status machine with role-guarded transitions. **[N]** Packing workflow (slip, checklist, inspection, packed weight/dims, parcel photo, dispatch time). Cancellation requests. | lifecycle transitions, permissions |
| **9 Shipping** | **[N]** Shiprocket provider behind the existing interface: serviceability, rates, shipment creation, AWB, label, pickup, tracking, cancel, return shipment, webhook (token-verified, deduplicated). **[R]** Manual provider as a fallback. Tracking events are shown only from real provider events or clearly labelled manual entries. | provider contract tests against a recorded fake, webhook dedupe |
| **10 Returns & support** | **[A]** Returns: pickup, inspection outcome, restock decision, refund linked to the original payment, replacement orders. **[A]** Support threads. **[A]** Branded email templates. | returns/refunds/replacement, no automatic restock |
| **11 Reports** | **[A]** Rewrite reports: sales (gross / refunds / net), orders by status, contribution by product (labelled **not profit**), inventory valuation, slow movers, supplier purchases, stock movements, shipping costs, settlements, return/damage rates, coupon performance; CSV/XLSX. | report totals reconcile with ledgers |
| **12 Security, E2E, deploy** | Full end-to-end run of your §25 scenario. Security review, backups, production config, deployment. | full suite + E2E |

---

## 5. Files to create or modify

**Removed (backend):** `app/modules/sellers/`, `app/modules/ledger/`, `app/modules/marketplace/` (archived), seller routers in `orders/`, seller parts of `admin/finance.py`, `tests/test_sellers.py`, `tests/test_marketplace.py`, and the marketplace Celery tasks.

**Removed (frontend):** `src/app/seller/**`, `src/app/(storefront)/sell`, `src/app/(storefront)/artists/**`, `src/app/admin/sellers/**`, `src/app/admin/marketplaces`, `src/components/marketplace/**`, `components/dashboard/seller-gate.tsx`, `components/messaging/message-seller.tsx`.

**New (backend):**
- `app/modules/suppliers/` (models, schemas, router, service)
- `app/modules/purchasing/` (POs, receipts, invoices, payments)
- `app/modules/costing/`
- `app/modules/fulfilment/` (shipments, packing)
- `app/modules/shipping/shiprocket.py`, `app/modules/shipping/webhooks.py`
- `app/modules/support/` (from messaging)
- `app/modules/newsletter/`
- migrations `0010_remove_marketplace.py`, `0011_suppliers_purchasing.py`, `0012_inventory_costing.py`, `0013_fulfilment_shipping.py`, …
- tests for each module.

**Modified (backend):**
- `catalog/*`, `inventory/*`, `cart/*`, `orders/*` (largest change)
- `payments/*` (seller references), `promotions/*`, `reviews/*`, `messaging → support`
- `admin/*`, `platform/*` → settings
- `identity` role seeds, `workers/*`, `api/router.py`, `core/config.py`
- `demo_seed.py` rewritten: YAQUT products and suppliers, clearly marked **DEMO**, dev-only.

**New and modified (frontend):**
- Theme tokens in `globals.css`, logo and brand components
- Homepage sections, product page details, newsletter form, contact page
- `/admin/products` editor (moved from the seller centre)
- `/admin/inventory` (stock, counts, movements, low stock)
- `/admin/suppliers`, `/admin/purchase-orders` (+ receive screen), `/admin/supplier-invoices`
- `/admin/shipments` (packing and dispatch), `/admin/support`
- Reworked `/admin` dashboard and `/admin/reports`
- Guest checkout screens if approved.

**Docs:** README, `.env.example`, PROGRESS.md (restarted for YAQUT), this plan.

---

## 6. External services, credentials and approximate costs

The prices below are approximate and from memory. **Verify them on each provider's pricing page before committing.**

| Service | Needed for | Credentials / env vars | Approx. cost |
|---|---|---|---|
| Razorpay | Payments, refunds | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` (separate test and live sets); `NEXT_PUBLIC_RAZORPAY_KEY_ID` | No setup fee on the standard plan; about 2% per transaction (varies by method) + GST on the fee |
| Shiprocket | Courier booking, tracking | `SHIPPING_PROVIDER=shiprocket`, `SHIPROCKET_API_EMAIL`, `SHIPROCKET_API_PASSWORD` (dedicated API user), `SHIPROCKET_WEBHOOK_TOKEN` | Pay per shipment (freight by weight/zone), plans vary. To my knowledge there is **no public sandbox**: testing means creating real shipments and cancelling them before pickup, which needs your approval. |
| Email: Resend *or* SMTP | Transactional email | `EMAIL_BACKEND`, `RESEND_API_KEY` or `SMTP_*`, `EMAIL_FROM` (verified domain) | Resend free tier is a few thousand emails a month |
| Storage: S3-compatible (recommended: Cloudflare R2) *or* Cloudinary | Product images, private supplier docs | `S3_*` (already supported) | R2: free tier around 10 GB with no egress fees. Cloudinary also has a free tier but would need a new adapter. |
| Hosting | See §7 | — | See §7 |
| Domain + DNS | yaqut… domain, email SPF/DKIM | — | about ₹800–1,500 a year |
| WhatsApp Business API | Optional, later | BSP credentials | Per-conversation charges from Meta plus BSP fees. **Deferred**; transactional only, never unsolicited promotions. |

Removed variables: `MARKETPLACE_LIVE_PUBLISHING`, `MARKETPLACE_SANDBOX_LATENCY_MS`. `DATA_ENCRYPTION_KEY` stays (refresh tokens, supplier bank details if stored).

Added variables: `SHIPPING_PROVIDER`, `SHIPROCKET_*`. The warehouse address, business legal details, COD limits and fallback shipping rates live in **business settings** (editable in admin), not in env vars.

---

## 7. Security and deployment

**Security.** Everything already implemented stays: Argon2id, rotating refresh tokens, HttpOnly + CSRF, RBAC on every route, rate limits, upload re-encoding, private bucket for documents, audit log, outbox idempotency, and the production boot check against dev secrets. Added:
- supplier documents and invoices in private storage with presigned access
- the staff role cannot read finance, settings or credentials
- shipping webhooks token-verified and deduplicated
- the DPDP Act 2023: privacy notice, data export/delete on request, minimal data collection
- daily database backups with a tested restore.

**Deployment options for a ₹25–50k budget.** Most of that budget should go into inventory, not hosting.

| Option | Monthly cost (approx.) | Notes |
|---|---|---|
| **A. One small VPS** (e.g. 2 vCPU / 4 GB) running the existing Docker Compose + Caddy TLS | about ₹600–1,500 | Cheapest and already matches the repo. You are responsible for OS updates and backups (I would script nightly `pg_dump` to R2). |
| **B. Spec stack: Vercel + Render** | about $35–60 (₹3,000–5,000) | Render needs four services: API, Celery worker (+beat), managed Postgres and Redis. **Vercel's free Hobby plan does not allow commercial use**, so a shop needs Vercel Pro (about $20 per member per month), or Next.js can run on Render too. |

**Recommendation:** Option A at launch, moving to B (or a managed database) once sales justify it. The code is identical for both.

**Never without your explicit approval:** switching Razorpay to live keys, booking real courier shipments, running production migrations, or adding any paid service.

---

## 8. Risks

1. **The orders refactor (about 2,750 lines)** is the highest-risk change. The existing order, checkout and fulfilment tests are adapted first, so they catch regressions.
2. **Courier testing.** Without a Shiprocket sandbox, the integration is tested against a recorded fake. A real end-to-end test needs a live account and cancelled test shipments.
3. **Tax and compliance.** Have a CA confirm:
   - GST registration (online inter-state sales generally require it);
   - the correct HSN codes and GST rates per product type (paper prints, hand-painted art, wood and brass differ);
   - invoice format.
   Packaged goods sold online must carry **Legal Metrology** declarations: MRP, manufacturer/packer, country of origin, net quantity. The **Consumer Protection (E-Commerce) Rules 2020** require a grievance officer and disclosed policies. I will build configurable fields for all of this but cannot give legal advice.
4. **Images and content.** The storefront will show only your real product photos. Demo data stays development-only and is clearly labelled. No fake reviews or testimonials, and no invented addresses or registration numbers: placeholders appear until you supply verified details.
5. **Quranic items.** You may want specific packaging, handling and return rules for products with Quranic text. These become product-level care and return flags.
6. **Budget.** Keep fixed monthly costs low (§7) so stock purchases aren't squeezed.

---

## 9. Decisions needed before Phase 1

| # | Decision | My recommendation |
|---|---|---|
| 1 | Refactor this repo on a `yaqut` branch (marketplace kept in a tag), or start a new repo? | **Refactor on a branch.** About 70% reuse, and the security and inventory work is already tested. |
| 2 | Marketplace channel framework (selling YAQUT stock on Amazon/Etsy later): remove, or archive and disable? | **Archive in the tag; remove from the code.** Revisit after launch. |
| 3 | Guest checkout? | **Yes**: email + phone, with an emailed link to track the order; account optional. It increases conversion. |
| 4 | COD at launch? | **Yes, with a limit** (e.g. ₹3,000) and an optional COD fee. You control it in settings. |
| 5 | Money as integer paise instead of Decimal? | **Keep paise.** Exact, already used, no floats. |
| 6 | Costing method? | **Weighted-average landed cost**, GST input credit kept separate. |
| 7 | Hosting at launch? | **One VPS** (Option A). |
| 8 | Image storage? | **S3-compatible (Cloudflare R2)**: already supported, no new adapter. |
| 9 | Support messaging: keep as customer ↔ YAQUT support threads? | **Yes.** |
| 10 | Do you already have Shiprocket and Razorpay accounts, GST registration and a domain? | Needed before Phases 7 and 9. Development can proceed without them. |
