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
| 6 Checkout, orders & payments | ⏳ | |
| 7 Seller fulfilment & shipping | ⏳ | |
| 8 Admin & finance | ⏳ | |
| 9 Marketplace framework (sandbox only) | ⏳ | |
| 10 Reviews, messaging, notifications | ⏳ | |

## Not yet verified against real services
- Google OAuth (needs real client id/secret)
- Celery worker/beat runtime (outbox relay currently runnable via `python -m app.cli relay-outbox`)
