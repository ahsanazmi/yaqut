# Development Progress

Legend: ✅ done & verified · 🟡 partial · ⏳ not started

## Decisions adopted (defaults from ARCHITECTURE_PLAN §11; change any time)
| # | Decision | Adopted |
|---|---|---|
| D1 | Reordered roadmap | Yes |
| D2 | Seller payouts | Razorpay Route as target; ledger + manual/RazorpayX payout recording first |
| D3 | Storage | S3-compatible (SeaweedFS in dev; R2/S3 in prod). KYC docs in private bucket |
| D4 | Frontend | One Next.js app with route groups |
| D5 | Market | India-only, INR |
| D6 | Language | English UI; Arabic/Urdu content support (Amiri, Noto Nastaliq Urdu) |
| D7 | Seller GSTIN | Optional at registration; flagged for CA review before launch |
| D8 | Product moderation | Admin review required (pending_review → active) |

Brand name "Qalam" is a placeholder (frontend/src/lib/site.ts).

## Phases
| Phase | Status | Notes |
|---|---|---|
| 1 Architecture | ✅ | docs/ARCHITECTURE_PLAN.md, git init |
| 2 Setup | ✅ | Compose (Postgres :5433, Redis :6380, Mailpit :8025, SeaweedFS :8333), FastAPI core, Alembic, Celery, Next.js 16 + shadcn theme, CI |
| 3 Auth & RBAC | ✅ | Argon2id, JWT access (15m) + rotating refresh with reuse detection, HttpOnly cookies + CSRF double-submit, roles/permissions seeded, email verify, password reset, Google OAuth (code present; untested until credentials exist), outbox + email, audit log, rate limits, `python -m app.cli create-admin`. 18 API tests. Frontend auth pages + proxy.ts |
| 4 Seller onboarding & catalog | ✅ | Seller application (PAN encrypted, GSTIN/IFSC/PIN validation), private KYC uploads (magic-byte/decode validated, re-encoded), payout account (encrypted), submit → admin approve/reject/suspend/reactivate (grants seller role), commission override, store branding. Products with up to 3 options → variants (Shopify-style option1..3), custom personalisation fields, sanitized HTML, tags, images (re-encoded WebP, EXIF stripped), moderation workflow. Centralized inventory with atomic reservations (10-way race test: exactly 1 wins), commit/release/expire, append-only movements, `inventory.changed` outbox events. Categories seeded (12). Seller centre + admin moderation UIs. 35 API tests |
| 5 Storefront | ✅ | Public catalog API (full-text + trigram search, category/price/stock/personalisation filters, sorts, price facets, related, /home, artists, view counter), guest + account cart (HttpOnly cart token, merge on login, live repricing, stock & personalisation validation), wishlist, address book. Frontend: Islamic-inspired storefront (arch frames, Italiana/Jost/Amiri/Nastaliq), home, shop, category, product detail (gallery, variant picker, personalisation, JSON-LD), artists & stores, cart, wishlist, sell landing, account overview/addresses/profile. 43 backend tests; `next build` passes |
| 6 Checkout, orders & payments | ✅ | Checkout quote (per-seller shipping, GST-inclusive tax, COD rules), platform/seller coupons with exact pro-rata paise allocation and usage limits, idempotent order placement (Idempotency-Key) split into seller sub-orders (CAL-YYYY-NNNNNN-A/B), stock reserved with TTL (online) or committed (COD), Razorpay orders + checkout signature verify + server-side capture/amount check, signed & deduplicated webhooks, late-payment revive-or-auto-refund, refunds table with retry, commission rules (seller > override > category > default), seller wallet ledger (sale credit, commission, TCS, TDS; idempotent), order/seller notifications (email + in-app), Celery beat (outbox relay, unpaid-order expiry, reservation expiry, refund retry). Frontend checkout, order list/detail with pay-now/cancel. 64 backend tests; `next build` passes |
| 7 Seller fulfilment & shipping | ✅ | Seller-order state machine with role-guarded transitions (accept / decline / pack / ship / deliver / cancel), manual shipping provider behind a provider interface (carrier + AWB, known-carrier tracking links; aggregator APIs plug in later), restock + per-parcel Razorpay refund + ledger reversal on decline/cancel, customer parcel cancellation before acceptance, auto-cancel after 72 h, returns (request within window → approve/decline → receive with optional restock → refund + proportional ledger debit), COD earnings accrue on delivery, pending → available release after the return window, seller dashboard (KPIs + daily sales chart), orders, returns, earnings ledger, packing slip print; customer tracking, parcel cancel, returns pages; shipping/return notifications. 73 backend tests; `next build` passes |
| 8 Admin & finance | ✅ | Admin dashboard (30-day GMV/orders/AOV/commission, daily sales, top stores, work queues), orders (filters, detail with parcels/payments/refunds/history, admin parcel cancel, confirm delivery, goodwill/partial refunds optionally charged to the seller, idempotent), customers (detail, suspend/reactivate with session revocation), finance (seller balances, payouts debit available → mark paid with UTR or cancel/fail with re-credit, manual COD refund processing, commission rules CRUD, summary), coupons CRUD, CMS (homepage banners with images and schedules, sanitized HTML pages, FAQs) with public /faq and /pages/[slug] and a footer built from published pages, staff invites (72 h set-password link) and role changes (only super admins grant admin), validated runtime settings, filterable audit log, reports (JSON preview, CSV with formula escaping, XLSX) for admins and sellers. 84 backend tests; `next build` passes |
| 9 Marketplace framework (sandbox only) | ✅ | Adapter interface + registry (capabilities, error kinds retryable/auth/validation/fatal), sandbox adapter (credential checks, latency, rate limit, category attribute rules, remote rejection, forced errors, simulated buyer-order queue). Three activation gates: marketplace switch (refused without an adapter), account status (verified credentials), `MARKETPLACE_LIVE_PUBLISHING`. Seller accounts with Fernet-encrypted credentials (never returned; hint only), per-account buffer/markup/made-to-order qty/auto-import. Admin category mappings with required-attribute defaults. Listings per variant with validation (gates, active product, mapping, required attributes, images, price) and exclusive mode for one-of-a-kind pieces. Durable sync-job queue (coalesced per listing, exponential backoff, dead after 6 attempts, manual retry, SKIP LOCKED workers) with redacted logs. `inventory.changed` pushes sellable qty (available − buffer) to every synced listing. Order import reserves+commits through the inventory service; insufficient stock or unknown SKU → oversell conflict (seller email + in-app, admin in-app), retry after restock or cancel on the marketplace (restocks). Ship confirmation, acknowledgement. Celery beat `marketplace.run_jobs` (15 s) and `marketplace.schedule_imports` (5 min). Real marketplaces (Amazon.in, Flipkart, Etsy, Meesho, Shopify, eBay) listed with access requirements and disabled: no adapter until official API access exists. Seller and admin UIs. 91 backend tests; `next build` passes |
| 10 Reviews, messaging, notifications | ⏳ | |

## Not yet verified against real services
- No real marketplace adapter exists. Amazon SP-API, Flipkart, Etsy, Shopify and eBay adapters must be written against official docs once API access is approved; Meesho has no public seller API
- Marketplace price changes on the website are pushed when the seller clicks “Sync now” (or republishes); automatic price push on product edits is not wired yet
- Courier aggregator APIs (Shiprocket/Delhivery): not integrated; sellers enter tracking manually
- COD refunds are paid outside the system (bank/UPI) and recorded by an admin with the transfer reference
- Payouts are bank transfers made outside the system; an admin records the UTR. RazorpayX automated payouts not integrated
- Phase 8 admin screens are covered by API tests, typecheck and `next build`, but have not yet been clicked through in a browser with a seeded admin account
- Google OAuth (needs real client id/secret)
- Razorpay against the real test-mode API: integration is tested against an in-process fake of the REST API (httpx MockTransport) with real HMAC signatures. Needs RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET / RAZORPAY_WEBHOOK_SECRET (test mode) and a public webhook URL to verify end-to-end
- TCS (GST s.52) / TDS (s.194-O) rates and base: configurable in settings (`tax`), computed on seller taxable value; needs CA review before launch

## Verified runtime checks
- Phase 9 beat tasks `marketplace.run_jobs` and `marketplace.schedule_imports` executed successfully against the dev database
- Phase 7 beat tasks `orders.auto_cancel_unaccepted` and `ledger.release_matured_funds` executed successfully against the dev database
- Celery worker + beat (Phase 6): `outbox.relay` runs every 10 s via beat; `orders.expire_unpaid`, `inventory.expire_reservations`, `payments.retry_refunds` executed successfully against the dev database
