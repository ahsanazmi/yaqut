# Development Progress

Legend: ✅ done & verified · 🟡 partial · ⏳ not started

## YAQUT (single-owner D2C), branch `yaqut`

The platform was converted from a multi-vendor marketplace into YAQUT's own shop. The last marketplace version is tagged `marketplace-v1` (commit `1171140`). Plan: [YAQUT_PHASE0_PLAN.md](YAQUT_PHASE0_PLAN.md).

| Phase | Status | Notes |
|---|---|---|
| 0 Audit & plan | ✅ | Approved. Integer paise, weighted-average landed cost, single VPS, Cloudflare R2, COD with an owner-set limit, guest checkout later |
| 1 Remove marketplace, rebrand, catalogue | ✅ | Migration 0010 (one-way) removes sellers, stores, commissions, ledger/payouts, marketplace channels and the seller role; orders become single-owner (one order, one shipment flow); seller data folded into orders/returns/reviews/messages. YAQUT branding (burgundy, ivory, charcoal, muted gold, beige). The 7 categories. Product fields: care instructions, shipping note, stock display, SEO, featured. Admin: products, inventory list with reasoned adjustments and per-SKU movement history, order work queues and the full status flow (process → pack → ready → dispatch with courier + tracking → out for delivery → delivered; cancel; internal note; refunds), returns with an explicit restock decision, dashboard, finance & reports, coupons, settings (GSTIN), review replies as YAQUT, support threads, newsletter list. Storefront: new homepage (real reviews only, hidden when empty), product page details, order progress, "Ask YAQUT" support messages, double opt-in newsletter (migration 0011). Demo seed rewritten (no reviews, placeholder policy pages). 89 backend tests; ruff, eslint, `tsc` and `next build` pass |
| 2+ | ⏳ | Suppliers & purchase orders, costing, Razorpay test-mode verification, Shiprocket, packing slips/invoices, guest checkout, SEO, policy content: see the plan |

### Phase 1 notes for the owner
- Homepage copy, the "Why YAQUT" points and the brand story are first drafts: review and replace them in the code or CMS.
- Policy pages are placeholders with `[bracketed]` fields. Fill in real details before launch; nothing is invented.
- The newsletter collects confirmed subscribers only. There is no campaign sending yet.
- The dev database was migrated in place, so former demo sellers remain as ordinary customer accounts. Reset and reseed it for a clean demo (a backup was taken before migration 0010).
- Not yet clicked through in a browser end-to-end; covered by API tests, typecheck and production build.

## Marketplace history (superseded)

Phases 1–10 built a multi-vendor marketplace (auth & RBAC, catalogue, storefront, checkout & Razorpay, fulfilment, admin & finance, a sandbox marketplace-channel framework, reviews & messaging). Phase 1 of YAQUT removed the seller, payout, commission and marketplace-channel parts. Everything else (auth, catalogue, inventory reservations, cart, checkout, Razorpay, outbox, CMS, reports, reviews, notifications) carries over. Full details are in git history at tag `marketplace-v1`.

## Not yet verified against real services
- Razorpay against the real test-mode API: integration is tested against an in-process fake of the REST API (httpx MockTransport) with real HMAC signatures. Needs RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET / RAZORPAY_WEBHOOK_SECRET (test mode) and a public webhook URL to verify end-to-end
- Courier aggregator (Shiprocket): not integrated; staff enter the courier and tracking number manually
- COD refunds are paid outside the system (bank/UPI) and recorded by an admin with the transfer reference
- Google OAuth (needs real client id/secret)
- Resend email (needs an API key); SMTP verified with Mailpit

## Verified runtime checks
- Celery worker + beat: `outbox.relay` runs every 10 s via beat; `orders.expire_unpaid`, `inventory.expire_reservations`, `payments.retry_refunds` executed successfully against the dev database
- Migrations 0010 and 0011 applied to the dev database; `alembic check` reports no drift
- `seed-demo` verified on a scratch database: five orders in the expected states, no reviews, outbox drained
