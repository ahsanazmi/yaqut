"""Dashboard figures and exportable reports (JSON, CSV, XLSX).

Sales figures count orders that were confirmed (paid online, or COD accepted). "Gross" is what
customers were charged; "net" subtracts refunds. None of these figures is profit: stock,
packaging, shipping and gateway costs are not deducted here.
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
from app.modules.catalog.models import Category, Product, ProductVariant
from app.modules.identity.models import Role, User
from app.modules.inventory.models import Inventory
from app.modules.orders.models import IN_TRANSIT_STATUSES, Order, OrderItem, ReturnRequest
from app.modules.payments.models import Refund

router = APIRouter(prefix="/admin", tags=["admin: reports"])
ReportsExport = Annotated[User, Depends(require_permission("reports:export"))]

CONFIRMED = Order.placed_at.is_not(None)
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


# ---------------------------------------------------------------- report builders


async def sales_by_day(session, start, end):
    day = func.date_trunc("day", Order.placed_at).label("day")
    stmt = (
        select(
            day,
            func.count(),
            func.sum(Order.subtotal_paise),
            func.sum(Order.discount_paise),
            func.sum(Order.shipping_paise),
            func.sum(Order.total_paise),
            func.sum(Order.refunded_paise),
            func.sum(Order.tax_paise),
        )
        .where(CONFIRMED, Order.placed_at >= start, Order.placed_at < end)
        .group_by(day)
        .order_by(day)
    )
    rows = [
        {
            "date": d.date().isoformat(),
            "orders": n,
            "subtotal_paise": int(sub or 0),
            "discount_paise": int(disc or 0),
            "shipping_paise": int(ship or 0),
            "gross_paise": int(gross or 0),
            "refunds_paise": int(ref or 0),
            "net_paise": int(gross or 0) - int(ref or 0),
            "gst_included_paise": int(tax or 0),
        }
        for d, n, sub, disc, ship, gross, ref, tax in (await session.execute(stmt)).all()
    ]
    cols = [
        ("date", "Date"),
        ("orders", "Orders"),
        ("subtotal_paise", "Item value"),
        ("discount_paise", "Discounts"),
        ("shipping_paise", "Shipping charged"),
        ("gross_paise", "Gross sales"),
        ("refunds_paise", "Refunds"),
        ("net_paise", "Net sales"),
        ("gst_included_paise", "GST included"),
    ]
    return cols, rows


async def sales_by_product(session, start, end):
    net = OrderItem.line_total_paise - OrderItem.discount_paise
    stmt = (
        select(
            OrderItem.sku,
            OrderItem.product_title,
            func.sum(OrderItem.quantity),
            func.sum(net),
            func.sum(OrderItem.quantity).filter(OrderItem.status.in_(("refunded",))),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .where(CONFIRMED, Order.placed_at >= start, Order.placed_at < end, OrderItem.status != "cancelled")
        .group_by(OrderItem.sku, OrderItem.product_title)
        .order_by(func.sum(net).desc())
    )
    rows = [
        {
            "sku": sku,
            "product": t,
            "units": int(u or 0),
            "sales_paise": int(v or 0),
            "units_returned": int(r or 0),
        }
        for sku, t, u, v, r in (await session.execute(stmt)).all()
    ]
    cols = [
        ("sku", "SKU"),
        ("product", "Product"),
        ("units", "Units sold"),
        ("sales_paise", "Sales (after discounts)"),
        ("units_returned", "Units refunded"),
    ]
    return cols, rows


async def sales_by_category(session, start, end):
    stmt = (
        select(
            Category.name,
            func.sum(OrderItem.quantity),
            func.sum(OrderItem.line_total_paise - OrderItem.discount_paise),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .join(Product, Product.id == OrderItem.product_id)
        .join(Category, Category.id == Product.category_id)
        .where(CONFIRMED, Order.placed_at >= start, Order.placed_at < end, OrderItem.status != "cancelled")
        .group_by(Category.name)
        .order_by(func.sum(OrderItem.line_total_paise).desc())
    )
    rows = [
        {"category": c, "units": int(u or 0), "sales_paise": int(s or 0)}
        for c, u, s in (await session.execute(stmt)).all()
    ]
    return [("category", "Category"), ("units", "Units"), ("sales_paise", "Sales (after discounts)")], rows


async def order_lines(session, start, end):
    stmt = (
        select(OrderItem, Order)
        .join(Order, Order.id == OrderItem.order_id)
        .where(CONFIRMED, Order.placed_at >= start, Order.placed_at < end)
        .order_by(Order.placed_at, Order.order_number)
        .limit(50_000)
    )
    rows = []
    for item, order in (await session.execute(stmt)).all():
        addr = order.shipping_address or {}
        rows.append(
            {
                "date": order.placed_at,
                "order_number": order.order_number,
                "status": order.status,
                "payment_method": order.payment_method,
                "sku": item.sku,
                "product": item.product_title,
                "variant": item.variant_title,
                "hsn": item.hsn_code or "",
                "quantity": item.quantity,
                "unit_price_paise": item.unit_price_paise,
                "discount_paise": item.discount_paise,
                "tax_paise": item.tax_paise,
                "line_net_paise": item.line_total_paise - item.discount_paise,
                "item_status": item.status,
                "ship_city": addr.get("city"),
                "ship_state": addr.get("state"),
                "ship_pin": addr.get("postal_code"),
            }
        )
    cols = [
        ("date", "Date"),
        ("order_number", "Order"),
        ("status", "Order status"),
        ("payment_method", "Payment"),
        ("sku", "SKU"),
        ("product", "Product"),
        ("variant", "Variant"),
        ("hsn", "HSN"),
        ("quantity", "Qty"),
        ("unit_price_paise", "Unit price"),
        ("discount_paise", "Discount"),
        ("tax_paise", "GST included"),
        ("line_net_paise", "Line total"),
        ("item_status", "Item status"),
        ("ship_city", "City"),
        ("ship_state", "State"),
        ("ship_pin", "PIN"),
    ]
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


async def stock_on_hand(session, start, end):
    """Current stock (the date range is ignored)."""
    stmt = (
        select(ProductVariant, Product.title, Product.status, Inventory)
        .join(Product, Product.id == ProductVariant.product_id)
        .join(Inventory, Inventory.variant_id == ProductVariant.id)
        .where(Product.deleted_at.is_(None), ProductVariant.is_active.is_(True))
        .order_by(Product.title, ProductVariant.position)
    )
    rows = [
        {
            "sku": v.sku,
            "product": title,
            "variant": v.title,
            "product_status": st,
            "tracking": inv.tracking_mode,
            "on_hand": inv.on_hand,
            "reserved": inv.reserved,
            "available": inv.on_hand - inv.reserved,
            "reorder_at": inv.low_stock_threshold,
            "price_paise": v.price_paise,
        }
        for v, title, st, inv in (await session.execute(stmt)).all()
    ]
    cols = [
        ("sku", "SKU"),
        ("product", "Product"),
        ("variant", "Variant"),
        ("product_status", "Status"),
        ("tracking", "Tracking"),
        ("on_hand", "On hand"),
        ("reserved", "Reserved"),
        ("available", "Available"),
        ("reorder_at", "Reorder at"),
        ("price_paise", "Retail price"),
    ]
    return cols, rows


ADMIN_REPORTS = {
    "sales-by-day": sales_by_day,
    "sales-by-product": sales_by_product,
    "sales-by-category": sales_by_category,
    "order-lines": order_lines,
    "refunds": refunds_report,
    "stock-on-hand": stock_on_hand,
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


# ---------------------------------------------------------------- dashboard


@router.get("/dashboard", summary="Business overview")
async def dashboard(user: StaffUser, session: DB):
    if not (user.has_role("super_admin") or {"finance:read", "orders:read"} & user.permission_codes):
        raise Forbidden("Missing permission: finance:read or orders:read")
    now = datetime.now(UTC)
    start = now - timedelta(days=30)
    gross, refunded, orders = (
        await session.execute(
            select(
                func.coalesce(func.sum(Order.total_paise), 0),
                func.coalesce(func.sum(Order.refunded_paise), 0),
                func.count(),
            ).where(CONFIRMED, Order.placed_at >= start)
        )
    ).one()
    status_counts = dict(
        (
            await session.execute(
                select(Order.status, func.count())
                .where(CONFIRMED, Order.placed_at >= start)
                .group_by(Order.status)
            )
        ).all()
    )
    new_customers = await session.scalar(
        select(func.count()).where(User.created_at >= start, ~User.roles.any(Role.is_staff.is_(True)))
    )
    day = func.date_trunc("day", Order.placed_at).label("d")
    daily = (
        await session.execute(
            select(day, func.sum(Order.total_paise - Order.refunded_paise))
            .where(CONFIRMED, Order.placed_at >= start)
            .group_by(day)
            .order_by(day)
        )
    ).all()
    best = (
        await session.execute(
            select(OrderItem.product_title, func.sum(OrderItem.quantity).label("u"))
            .join(Order, Order.id == OrderItem.order_id)
            .where(CONFIRMED, Order.placed_at >= start, OrderItem.status != "cancelled")
            .group_by(OrderItem.product_title)
            .order_by(func.sum(OrderItem.quantity).desc())
            .limit(5)
        )
    ).all()
    tracked = (
        select(func.count())
        .select_from(Inventory)
        .join(ProductVariant, ProductVariant.id == Inventory.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(
            Inventory.tracking_mode == "tracked",
            ProductVariant.is_active.is_(True),
            Product.status == "active",
            Product.deleted_at.is_(None),
        )
    )
    available = Inventory.on_hand - Inventory.reserved
    out_of_stock = await session.scalar(tracked.where(available <= 0))
    low_stock = await session.scalar(tracked.where(available > 0, available <= Inventory.low_stock_threshold))
    retail_value = await session.scalar(
        select(func.coalesce(func.sum(Inventory.on_hand * ProductVariant.price_paise), 0))
        .join(ProductVariant, ProductVariant.id == Inventory.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(Inventory.tracking_mode == "tracked", Product.deleted_at.is_(None))
    )
    recent = (
        await session.scalars(select(Order).where(CONFIRMED).order_by(Order.placed_at.desc()).limit(6))
    ).all()
    queues = {
        "to_process": await session.scalar(
            select(func.count()).where(Order.status.in_(("confirmed", "processing")))
        ),
        "to_dispatch": await session.scalar(
            select(func.count()).where(Order.status.in_(("packed", "ready_for_dispatch")))
        ),
        "in_transit": await session.scalar(select(func.count()).where(Order.status.in_(IN_TRANSIT_STATUSES))),
        "open_returns": await session.scalar(
            select(func.count()).where(ReturnRequest.status.in_(("requested", "approved", "received")))
        ),
        "manual_refunds": await session.scalar(
            select(func.count()).where(Refund.status == "pending", Refund.payment_id.is_(None))
        ),
        "low_stock": low_stock or 0,
        "out_of_stock": out_of_stock or 0,
    }
    net = int(gross) - int(refunded)
    return {
        "gross_sales_30d_paise": int(gross),
        "refunds_30d_paise": int(refunded),
        "net_sales_30d_paise": net,
        "orders_30d": orders or 0,
        "aov_30d_paise": int(gross) // orders if orders else 0,
        "delivered_30d": status_counts.get("delivered", 0),
        "cancelled_30d": status_counts.get("cancelled", 0),
        "new_customers_30d": new_customers or 0,
        "stock_retail_value_paise": int(retail_value or 0),
        "daily_sales": [{"date": d.date().isoformat(), "total_paise": int(t or 0)} for d, t in daily],
        "best_sellers": [{"product_title": t, "units": int(u or 0)} for t, u in best],
        "recent_orders": [
            {
                "id": o.id,
                "order_number": o.order_number,
                "status": o.status,
                "total_paise": o.total_paise,
                "placed_at": o.placed_at,
            }
            for o in recent
        ],
        "queues": queues,
    }
