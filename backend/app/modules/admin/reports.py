"""Dashboard figures and exportable reports (JSON, CSV, XLSX) for admins and sellers.

Sales figures count orders that were placed (paid online, or COD confirmed) and not fully
cancelled; amounts are net of refunds unless a column says otherwise.
"""

import csv
import io
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from sqlalchemy import func, select

from app.api.deps import DB, StaffUser, require_permission
from app.core.errors import Forbidden, NotFound, ValidationFailed
from app.modules.catalog.models import Category, Product
from app.modules.identity.models import Role, User
from app.modules.ledger.models import Payout, SellerWallet
from app.modules.orders.models import Order, OrderItem, ReturnRequest, SellerOrder
from app.modules.payments.models import Refund
from app.modules.sellers.models import SellerProfile, SellerStore
from app.modules.sellers.router import ActiveSeller

router = APIRouter(prefix="/admin", tags=["admin: reports"])
seller_router = APIRouter(prefix="/seller/reports", tags=["seller-orders"])
ReportsExport = Annotated[User, Depends(require_permission("reports:export"))]

LIVE_SO = SellerOrder.status.notin_(("pending_payment", "cancelled", "rejected"))
Fmt = Literal["json", "csv", "xlsx"]


def _range(date_from: date | None, date_to: date | None) -> tuple[datetime, datetime]:
    end = date_to or datetime.now(UTC).date()
    start = date_from or end - timedelta(days=29)
    if start > end:
        raise ValidationFailed("Start date must be before end date")
    if (end - start).days > 366:
        raise ValidationFailed("Reports cover at most one year")
    return (
        datetime.combine(start, time.min, tzinfo=UTC),
        datetime.combine(end + timedelta(days=1), time.min, tzinfo=UTC),
    )


def _rupees(paise: int | None) -> float:
    return round((paise or 0) / 100, 2)


def render(name: str, columns: Sequence[tuple[str, str]], rows: list[dict], fmt: Fmt):
    """columns: (key, header). Keys ending in _paise are exported as rupees in CSV/XLSX."""
    if fmt == "json":
        return {"columns": [{"key": k, "label": h} for k, h in columns], "rows": rows}

    def cell(key, value):
        if key.endswith("_paise"):
            return _rupees(value)
        if isinstance(value, datetime):
            return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M")
        return value

    headers = [h + (" (₹)" if k.endswith("_paise") else "") for k, h in columns]
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(headers)
        for r in rows:
            # Prefix formula-like strings so spreadsheets never execute them (CSV injection).
            w.writerow(
                [
                    f"'{v}" if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v
                    for v in (cell(k, r.get(k)) for k, _ in columns)
                ]
            )
        return StreamingResponse(
            iter([buf.getvalue().encode("utf-8-sig")]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{name}-{stamp}.csv"'},
        )
    wb = Workbook()
    ws = wb.active
    ws.title = name[:31]
    ws.append(headers)
    for r in rows:
        ws.append([cell(k, r.get(k)) for k, _ in columns])
    for i, (k, _) in enumerate(columns, start=1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = 22 if k.endswith("_paise") else 18
    out = io.BytesIO()
    wb.save(out)
    return StreamingResponse(
        iter([out.getvalue()]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}-{stamp}.xlsx"'},
    )


# ---------------------------------------------------------------- report builders (optionally seller-scoped)


async def sales_by_day(session, start, end, seller_id=None):
    day = func.date_trunc("day", SellerOrder.created_at).label("day")
    stmt = (
        select(
            day,
            func.count(func.distinct(SellerOrder.order_id)),
            func.sum(SellerOrder.subtotal_paise),
            func.sum(SellerOrder.discount_paise),
            func.sum(SellerOrder.shipping_paise),
            func.sum(SellerOrder.refunded_paise),
            func.sum(SellerOrder.total_paise - SellerOrder.refunded_paise),
            func.sum(SellerOrder.commission_paise),
            func.sum(SellerOrder.seller_net_paise),
        )
        .where(LIVE_SO, SellerOrder.created_at >= start, SellerOrder.created_at < end)
        .group_by(day)
        .order_by(day)
    )
    if seller_id:
        stmt = stmt.where(SellerOrder.seller_id == seller_id)
    rows = [
        {
            "date": d.date().isoformat(),
            "orders": n,
            "items_paise": int(sub or 0),
            "discount_paise": int(disc or 0),
            "shipping_paise": int(ship or 0),
            "refunded_paise": int(ref or 0),
            "net_sales_paise": int(net or 0),
            "commission_paise": int(comm or 0),
            "seller_net_paise": int(sn or 0),
        }
        for d, n, sub, disc, ship, ref, net, comm, sn in (await session.execute(stmt)).all()
    ]
    cols = [
        ("date", "Date"),
        ("orders", "Orders"),
        ("items_paise", "Item sales"),
        ("discount_paise", "Discounts"),
        ("shipping_paise", "Shipping"),
        ("refunded_paise", "Refunds"),
        ("net_sales_paise", "Net sales"),
    ]
    cols += (
        [("seller_net_paise", "Your earnings")]
        if seller_id
        else [("commission_paise", "Commission"), ("seller_net_paise", "Seller payable")]
    )
    return cols, rows


async def sales_by_seller(session, start, end):
    stmt = (
        select(
            SellerStore.name,
            SellerProfile.legal_name,
            SellerProfile.gstin,
            func.count(),
            func.sum(SellerOrder.total_paise - SellerOrder.refunded_paise),
            func.sum(SellerOrder.commission_paise),
            func.sum(SellerOrder.tcs_paise),
            func.sum(SellerOrder.tds_paise),
            func.sum(SellerOrder.seller_net_paise),
        )
        .join(SellerProfile, SellerProfile.id == SellerOrder.seller_id)
        .join(SellerStore, SellerStore.seller_id == SellerProfile.id)
        .where(LIVE_SO, SellerOrder.created_at >= start, SellerOrder.created_at < end)
        .group_by(SellerStore.name, SellerProfile.legal_name, SellerProfile.gstin)
        .order_by(func.sum(SellerOrder.total_paise).desc())
    )
    rows = [
        {
            "store": s,
            "legal_name": ln,
            "gstin": g or "",
            "orders": n,
            "net_sales_paise": int(net or 0),
            "commission_paise": int(c or 0),
            "tcs_paise": int(tcs or 0),
            "tds_paise": int(tds or 0),
            "seller_net_paise": int(sn or 0),
        }
        for s, ln, g, n, net, c, tcs, tds, sn in (await session.execute(stmt)).all()
    ]
    cols = [
        ("store", "Store"),
        ("legal_name", "Legal name"),
        ("gstin", "GSTIN"),
        ("orders", "Orders"),
        ("net_sales_paise", "Net sales"),
        ("commission_paise", "Commission"),
        ("tcs_paise", "TCS"),
        ("tds_paise", "TDS"),
        ("seller_net_paise", "Seller payable"),
    ]
    return cols, rows


async def sales_by_category(session, start, end, seller_id=None):
    stmt = (
        select(
            Category.name,
            func.sum(OrderItem.quantity),
            func.sum(OrderItem.line_total_paise - OrderItem.discount_paise),
            func.sum(OrderItem.commission_paise),
        )
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .join(Product, Product.id == OrderItem.product_id)
        .join(Category, Category.id == Product.category_id)
        .where(
            LIVE_SO,
            OrderItem.status != "cancelled",
            SellerOrder.created_at >= start,
            SellerOrder.created_at < end,
        )
        .group_by(Category.name)
        .order_by(func.sum(OrderItem.line_total_paise).desc())
    )
    if seller_id:
        stmt = stmt.where(SellerOrder.seller_id == seller_id)
    rows = [
        {"category": c, "units": int(u or 0), "sales_paise": int(s or 0), "commission_paise": int(m or 0)}
        for c, u, s, m in (await session.execute(stmt)).all()
    ]
    cols = [("category", "Category"), ("units", "Units"), ("sales_paise", "Sales")]
    if not seller_id:
        cols.append(("commission_paise", "Commission"))
    return cols, rows


async def order_lines(session, start, end, seller_id=None):
    stmt = (
        select(OrderItem, SellerOrder, Order)
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            SellerOrder.status != "pending_payment",
            SellerOrder.created_at >= start,
            SellerOrder.created_at < end,
        )
        .order_by(SellerOrder.created_at, SellerOrder.sub_order_number)
        .limit(50_000)
    )
    if seller_id:
        stmt = stmt.where(SellerOrder.seller_id == seller_id)
    rows = []
    for item, so, order in (await session.execute(stmt)).all():
        addr = order.shipping_address or {}
        rows.append(
            {
                "date": so.created_at,
                "order_number": order.order_number,
                "sub_order_number": so.sub_order_number,
                "store": so.store_name,
                "status": so.status,
                "payment_method": order.payment_method,
                "sku": item.sku,
                "product": item.product_title,
                "hsn": item.hsn_code or "",
                "quantity": item.quantity,
                "unit_price_paise": item.unit_price_paise,
                "discount_paise": item.discount_paise,
                "tax_paise": item.tax_paise,
                "line_net_paise": item.line_total_paise - item.discount_paise,
                "commission_paise": item.commission_paise,
                "ship_city": addr.get("city"),
                "ship_state": addr.get("state"),
                "ship_pin": addr.get("postal_code"),
            }
        )
    cols = [
        ("date", "Date"),
        ("order_number", "Order"),
        ("sub_order_number", "Sub-order"),
        ("store", "Store"),
        ("status", "Status"),
        ("payment_method", "Payment"),
        ("sku", "SKU"),
        ("product", "Product"),
        ("hsn", "HSN"),
        ("quantity", "Qty"),
        ("unit_price_paise", "Unit price"),
        ("discount_paise", "Discount"),
        ("tax_paise", "GST included"),
        ("line_net_paise", "Line total"),
        ("commission_paise", "Commission"),
        ("ship_city", "City"),
        ("ship_state", "State"),
        ("ship_pin", "PIN"),
    ]
    if seller_id:
        cols = [c for c in cols if c[0] != "store"]
    return cols, rows


async def refunds_report(session, start, end):
    stmt = (
        select(Refund, Order.order_number, Order.payment_method)
        .join(Order, Order.id == Refund.order_id)
        .where(Refund.created_at >= start, Refund.created_at < end)
        .order_by(Refund.created_at)
    )
    rows = [
        {
            "date": r.created_at,
            "order_number": n,
            "payment_method": m,
            "amount_paise": r.amount_paise,
            "status": r.status,
            "reason": r.reason,
            "reference": r.provider_refund_id or "",
        }
        for r, n, m in (await session.execute(stmt)).all()
    ]
    cols = [
        ("date", "Date"),
        ("order_number", "Order"),
        ("payment_method", "Payment"),
        ("amount_paise", "Amount"),
        ("status", "Status"),
        ("reason", "Reason"),
        ("reference", "Reference"),
    ]
    return cols, rows


async def seller_balances(session, start, end):
    stmt = (
        select(SellerWallet, SellerStore.name, SellerProfile.legal_name)
        .join(SellerProfile, SellerProfile.id == SellerWallet.seller_id)
        .join(SellerStore, SellerStore.seller_id == SellerProfile.id)
        .order_by(SellerStore.name)
    )
    rows = [
        {
            "store": s,
            "legal_name": ln,
            "pending_paise": w.pending_paise,
            "available_paise": w.available_paise,
            "lifetime_earned_paise": w.lifetime_earned_paise,
            "lifetime_paid_paise": w.lifetime_paid_paise,
        }
        for w, s, ln in (await session.execute(stmt)).all()
    ]
    cols = [
        ("store", "Store"),
        ("legal_name", "Legal name"),
        ("pending_paise", "Pending"),
        ("available_paise", "Available"),
        ("lifetime_earned_paise", "Lifetime credited"),
        ("lifetime_paid_paise", "Paid out"),
    ]
    return cols, rows


ADMIN_REPORTS = {
    "sales-by-day": sales_by_day,
    "sales-by-seller": sales_by_seller,
    "sales-by-category": sales_by_category,
    "order-lines": order_lines,
    "refunds": refunds_report,
    "seller-balances": seller_balances,
}
SELLER_REPORTS = {
    "sales-by-day": sales_by_day,
    "sales-by-category": sales_by_category,
    "order-lines": order_lines,
}


@router.get("/reports/{name}", summary="Run a report (json) or download it (csv/xlsx)")
async def admin_report(
    name: str,
    _: ReportsExport,
    session: DB,
    date_from: date | None = None,
    date_to: date | None = None,
    format: Fmt = "json",  # noqa: A002
):
    builder = ADMIN_REPORTS.get(name)
    if builder is None:
        raise NotFound("Unknown report")
    start, end = _range(date_from, date_to)
    cols, rows = await builder(session, start, end)
    return render(name, cols, rows, format)


@seller_router.get("/{name}", summary="Run or download one of my reports")
async def seller_report(
    name: str,
    seller: ActiveSeller,
    session: DB,
    date_from: date | None = None,
    date_to: date | None = None,
    format: Fmt = "json",  # noqa: A002
):
    builder = SELLER_REPORTS.get(name)
    if builder is None:
        raise NotFound("Unknown report")
    start, end = _range(date_from, date_to)
    cols, rows = await builder(session, start, end, seller.id)
    return render(name, cols, rows, format)


# ---------------------------------------------------------------- dashboard


@router.get("/dashboard", summary="Marketplace overview")
async def dashboard(user: StaffUser, session: DB):
    if not (user.has_role("super_admin") or {"finance:read", "orders:read"} & user.permission_codes):
        raise Forbidden("Missing permission: finance:read or orders:read")
    now = datetime.now(UTC)
    start = now - timedelta(days=30)
    placed = (Order.placed_at.is_not(None), Order.status != "cancelled")
    gmv, orders = (
        await session.execute(
            select(func.coalesce(func.sum(Order.total_paise - Order.refunded_paise), 0), func.count()).where(
                *placed, Order.placed_at >= start
            )
        )
    ).one()
    commission = await session.scalar(
        select(func.coalesce(func.sum(SellerOrder.commission_paise), 0)).where(
            LIVE_SO, SellerOrder.created_at >= start
        )
    )
    new_customers = await session.scalar(
        select(func.count()).where(User.created_at >= start, ~User.roles.any(Role.is_staff.is_(True)))
    )
    day = func.date_trunc("day", Order.placed_at).label("d")
    daily = (
        await session.execute(
            select(day, func.sum(Order.total_paise - Order.refunded_paise))
            .where(*placed, Order.placed_at >= start)
            .group_by(day)
            .order_by(day)
        )
    ).all()
    top = (
        await session.execute(
            select(
                SellerOrder.store_name,
                func.sum(SellerOrder.total_paise - SellerOrder.refunded_paise).label("s"),
            )
            .where(LIVE_SO, SellerOrder.created_at >= start)
            .group_by(SellerOrder.store_name)
            .order_by(func.sum(SellerOrder.total_paise).desc())
            .limit(5)
        )
    ).all()
    from app.modules.catalog.models import Product as P

    queues = {
        "seller_applications": await session.scalar(
            select(func.count()).where(SellerProfile.status.in_(("submitted", "under_review")))
        ),
        "products_to_review": await session.scalar(select(func.count()).where(P.status == "pending_review")),
        "orders_awaiting_acceptance": await session.scalar(
            select(func.count()).where(SellerOrder.status == "awaiting_acceptance")
        ),
        "open_returns": await session.scalar(
            select(func.count()).where(ReturnRequest.status.in_(("requested", "approved", "received")))
        ),
        "manual_refunds": await session.scalar(
            select(func.count()).where(Refund.status == "pending", Refund.payment_id.is_(None))
        ),
        "payouts_processing": await session.scalar(select(func.count()).where(Payout.status == "processing")),
    }
    return {
        "gmv_30d_paise": int(gmv or 0),
        "orders_30d": orders or 0,
        "aov_30d_paise": int(gmv / orders) if orders else 0,
        "commission_30d_paise": int(commission or 0),
        "new_customers_30d": new_customers or 0,
        "daily_sales": [{"date": d.date().isoformat(), "total_paise": int(t or 0)} for d, t in daily],
        "top_sellers": [{"store_name": n, "sales_paise": int(s or 0)} for n, s in top],
        "queues": queues,
    }
