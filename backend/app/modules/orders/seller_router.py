"""Seller centre: fulfilment, returns, dashboard and earnings. Always scoped to the caller's seller id."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select

from app.api.deps import DB, CurrentUser
from app.core.errors import NotFound
from app.core.pagination import Page, PageParams, paginate
from app.core.storage import public_url
from app.modules.catalog.models import Product, ProductVariant
from app.modules.inventory.models import Inventory
from app.modules.ledger.models import SellerWallet, WalletTransaction
from app.modules.ledger.service import wallet_for
from app.modules.orders import fulfilment
from app.modules.orders.models import Order, OrderItem, OrderStatusHistory, ReturnRequest, SellerOrder
from app.modules.orders.schemas import (
    HistoryOut,
    NoteIn,
    ReasonIn,
    ReceiveReturnIn,
    ReturnDecisionIn,
    ReturnOut,
    SellerOrderDetailOut,
    SellerOrderSummaryOut,
    ShipIn,
    item_out,
    return_out,
    shipment_out,
)
from app.modules.payments import service as payments
from app.modules.sellers.models import SellerProfile
from app.modules.sellers.router import ActiveSeller
from app.modules.shipping.models import Shipment
from app.modules.shipping.providers import KNOWN_CARRIERS

router = APIRouter(prefix="/seller", tags=["seller-orders"])

ACTION_FOR_STATUS = {
    "accepted": "accept",
    "rejected": "reject",
    "ready_to_ship": "ready",
    "shipped": "ship",
    "delivered": "deliver",
    "cancelled": "cancel",
}
TABS = {
    "new": ("awaiting_acceptance",),
    "to_ship": ("accepted", "processing", "ready_to_ship"),
    "shipped": ("shipped",),
    "delivered": ("delivered", "return_requested", "returned", "refunded"),
    "cancelled": ("cancelled", "rejected"),
}


def allowed_actions(so: SellerOrder) -> list[str]:
    return [
        ACTION_FOR_STATUS[to]
        for to, roles in fulfilment.TRANSITIONS.get(so.status, {}).items()
        if "seller" in roles and to in ACTION_FOR_STATUS
    ]


async def _mine(session, seller: SellerProfile, so_id: uuid.UUID, *, lock: bool = False) -> SellerOrder:
    stmt = select(SellerOrder).where(SellerOrder.id == so_id, SellerOrder.seller_id == seller.id)
    if lock:
        stmt = stmt.with_for_update()
    so = await session.scalar(stmt)
    if so is None:
        raise NotFound("Order not found")
    return so


async def _detail(session, so: SellerOrder) -> SellerOrderDetailOut:
    order = await session.get(Order, so.order_id)
    shipments = (await session.scalars(select(Shipment).where(Shipment.seller_order_id == so.id))).all()
    returns = (
        await session.scalars(select(ReturnRequest).where(ReturnRequest.seller_order_id == so.id))
    ).all()
    hist = (
        await session.scalars(
            select(OrderStatusHistory)
            .where(OrderStatusHistory.seller_order_id == so.id)
            .order_by(OrderStatusHistory.id)
        )
    ).all()
    items_by_id = {i.id: i for i in so.items}
    addr = dict(order.shipping_address or {})
    if so.status in ("cancelled", "rejected") or (
        so.delivered_at and so.delivered_at < datetime.now(UTC) - timedelta(days=90)
    ):
        # Data minimisation: the seller no longer needs the full address.
        addr = {"full_name": addr.get("full_name"), "city": addr.get("city"), "state": addr.get("state")}
    return SellerOrderDetailOut(
        **{
            k: getattr(so, k)
            for k in SellerOrderDetailOut.model_fields
            if hasattr(so, k)
            and k not in ("items", "shipments", "returns", "history", "payment_method", "payment_status")
        },
        order_number=order.order_number,
        payment_method=order.payment_method,
        payment_status=order.payment_status,
        shipping_address=addr,
        customer_note=order.customer_note,
        placed_at=order.placed_at,
        allowed_actions=allowed_actions(so),
        items=[item_out(i) for i in so.items],
        shipments=[shipment_out(s) for s in shipments],
        returns=[return_out(r, items_by_id.get(r.order_item_id)) for r in returns],
        history=[HistoryOut.model_validate(h, from_attributes=True) for h in hist],
    )


# ---------------------------------------------------------------- orders


@router.get("/orders", response_model=Page[SellerOrderSummaryOut], summary="My orders (seller)")
async def list_orders(
    seller: ActiveSeller,
    session: DB,
    params: PageParams = Depends(),
    tab: str | None = Query(default=None, description="new | to_ship | shipped | delivered | cancelled"),
    q: str | None = Query(default=None, max_length=60),
):
    open_returns = (
        select(func.count())
        .where(
            ReturnRequest.seller_order_id == SellerOrder.id,
            ReturnRequest.status.in_(fulfilment.OPEN_RETURN_STATUSES),
        )
        .scalar_subquery()
    )
    stmt = (
        select(SellerOrder, Order, open_returns)
        .join(Order, Order.id == SellerOrder.order_id)
        .where(SellerOrder.seller_id == seller.id, SellerOrder.status != "pending_payment")
    )
    if tab in TABS:
        stmt = stmt.where(SellerOrder.status.in_(TABS[tab]))
    elif tab == "returns":
        stmt = stmt.where(open_returns > 0)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(SellerOrder.sub_order_number.ilike(like), Order.order_number.ilike(like)))
    rows, total = await paginate(session, stmt.order_by(SellerOrder.created_at.desc()), params, scalars=False)
    items = []
    for so, order, n_returns in rows:
        first = so.items[0] if so.items else None
        items.append(
            SellerOrderSummaryOut(
                id=so.id,
                sub_order_number=so.sub_order_number,
                order_number=order.order_number,
                status=so.status,
                payment_method=order.payment_method,
                customer_name=(order.shipping_address or {}).get("full_name") or "",
                city=(order.shipping_address or {}).get("city"),
                item_count=sum(i.quantity for i in so.items),
                first_item_title=first.product_title if first else None,
                first_item_image=public_url(first.image_key) if first and first.image_key else None,
                total_paise=so.total_paise,
                seller_net_paise=so.seller_net_paise,
                created_at=so.created_at,
                placed_at=order.placed_at,
                open_returns=n_returns or 0,
            )
        )
    return Page(items=items, total=total, page=params.page, page_size=params.page_size)


@router.get("/orders/carriers", summary="Courier suggestions for the ship form")
async def carriers(seller: ActiveSeller):
    return sorted(KNOWN_CARRIERS)


@router.get("/orders/{so_id}", response_model=SellerOrderDetailOut)
async def get_order(so_id: uuid.UUID, seller: ActiveSeller, session: DB):
    so = await _mine(session, seller, so_id)
    if so.status == "pending_payment":
        raise NotFound("Order not found")
    return await _detail(session, so)


@router.post("/orders/{so_id}/accept", response_model=SellerOrderDetailOut)
async def accept(
    so_id: uuid.UUID, seller: ActiveSeller, user: CurrentUser, session: DB, data: NoteIn | None = None
):
    so = await _mine(session, seller, so_id, lock=True)
    await fulfilment.accept(session, so, user, note=data.note if data else None)
    await session.commit()
    return await _detail(session, so)


@router.post("/orders/{so_id}/reject", response_model=SellerOrderDetailOut)
async def reject(so_id: uuid.UUID, data: ReasonIn, seller: ActiveSeller, user: CurrentUser, session: DB):
    so = await _mine(session, seller, so_id, lock=True)
    refund = await fulfilment.cancel(
        session, so, user, role="seller", reason=data.reason, to_status="rejected"
    )
    await session.commit()
    if refund:
        await payments.execute_refund(session, refund.id)
        await session.commit()
    return await _detail(session, so)


@router.post("/orders/{so_id}/cancel", response_model=SellerOrderDetailOut)
async def cancel(so_id: uuid.UUID, data: ReasonIn, seller: ActiveSeller, user: CurrentUser, session: DB):
    so = await _mine(session, seller, so_id, lock=True)
    refund = await fulfilment.cancel(session, so, user, role="seller", reason=data.reason)
    await session.commit()
    if refund:
        await payments.execute_refund(session, refund.id)
        await session.commit()
    return await _detail(session, so)


@router.post(
    "/orders/{so_id}/ready", response_model=SellerOrderDetailOut, summary="Mark packed / ready to ship"
)
async def ready(so_id: uuid.UUID, seller: ActiveSeller, user: CurrentUser, session: DB):
    so = await _mine(session, seller, so_id, lock=True)
    await fulfilment.mark_ready(session, so, user)
    await session.commit()
    return await _detail(session, so)


@router.post(
    "/orders/{so_id}/ship", response_model=SellerOrderDetailOut, summary="Add tracking and mark shipped"
)
async def ship(so_id: uuid.UUID, data: ShipIn, seller: ActiveSeller, user: CurrentUser, session: DB):
    so = await _mine(session, seller, so_id, lock=True)
    await fulfilment.ship(
        session,
        so,
        user,
        carrier=data.carrier,
        tracking_number=data.tracking_number,
        tracking_url=data.tracking_url,
        weight_grams=data.weight_grams,
    )
    await session.commit()
    return await _detail(session, so)


@router.post("/orders/{so_id}/deliver", response_model=SellerOrderDetailOut, summary="Confirm delivery")
async def deliver(so_id: uuid.UUID, seller: ActiveSeller, user: CurrentUser, session: DB):
    so = await _mine(session, seller, so_id, lock=True)
    await fulfilment.mark_delivered(session, so, user)
    await session.commit()
    return await _detail(session, so)


# ---------------------------------------------------------------- returns


@router.get("/returns", response_model=Page[ReturnOut], summary="Return requests for my orders")
async def list_returns(
    seller: ActiveSeller,
    session: DB,
    params: PageParams = Depends(),
    status: str | None = Query(default=None),
):
    stmt = (
        select(ReturnRequest, OrderItem, Order.order_number, SellerOrder.sub_order_number)
        .join(SellerOrder, SellerOrder.id == ReturnRequest.seller_order_id)
        .join(OrderItem, OrderItem.id == ReturnRequest.order_item_id)
        .join(Order, Order.id == ReturnRequest.order_id)
        .where(SellerOrder.seller_id == seller.id)
    )
    if status == "open":
        stmt = stmt.where(ReturnRequest.status.in_(fulfilment.OPEN_RETURN_STATUSES))
    elif status:
        stmt = stmt.where(ReturnRequest.status == status)
    rows, total = await paginate(
        session, stmt.order_by(ReturnRequest.created_at.desc()), params, scalars=False
    )
    return Page(
        items=[return_out(r, i, num, sub) for r, i, num, sub in rows],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


async def _my_return(session, seller, return_id) -> ReturnRequest:
    rr = await session.scalar(
        select(ReturnRequest)
        .join(SellerOrder, SellerOrder.id == ReturnRequest.seller_order_id)
        .where(ReturnRequest.id == return_id, SellerOrder.seller_id == seller.id)
        .with_for_update(of=ReturnRequest)
    )
    if rr is None:
        raise NotFound("Return not found")
    return rr


@router.post("/returns/{return_id}/decision", response_model=ReturnOut)
async def decide_return(
    return_id: uuid.UUID, data: ReturnDecisionIn, seller: ActiveSeller, user: CurrentUser, session: DB
):
    rr = await _my_return(session, seller, return_id)
    await fulfilment.decide_return(session, rr, user, approve=data.approve, note=data.note)
    await session.commit()
    return return_out(rr, await session.get(OrderItem, rr.order_item_id))


@router.post("/returns/{return_id}/receive", response_model=ReturnOut, summary="Item received back: refund")
async def receive_return(
    return_id: uuid.UUID, data: ReceiveReturnIn, seller: ActiveSeller, user: CurrentUser, session: DB
):
    rr = await _my_return(session, seller, return_id)
    refund = await fulfilment.receive_return(session, rr, user, restock=data.restock)
    await session.commit()
    await payments.execute_refund(session, refund.id)
    await session.commit()
    return return_out(rr, await session.get(OrderItem, rr.order_item_id))


# ---------------------------------------------------------------- dashboard & earnings


@router.get("/dashboard", summary="Seller dashboard figures")
async def dashboard(seller: ActiveSeller, session: DB):
    now = datetime.now(UTC)
    since = now - timedelta(days=30)
    live = SellerOrder.status.notin_(("pending_payment", "cancelled", "rejected"))
    counts = dict(
        (
            await session.execute(
                select(SellerOrder.status, func.count())
                .where(SellerOrder.seller_id == seller.id)
                .group_by(SellerOrder.status)
            )
        ).all()
    )
    sales_30d, orders_30d = (
        await session.execute(
            select(
                func.coalesce(func.sum(SellerOrder.total_paise - SellerOrder.refunded_paise), 0), func.count()
            ).where(SellerOrder.seller_id == seller.id, live, SellerOrder.created_at >= since)
        )
    ).one()
    daily = (
        await session.execute(
            select(
                func.date_trunc("day", SellerOrder.created_at).label("d"), func.sum(SellerOrder.total_paise)
            )
            .where(SellerOrder.seller_id == seller.id, live, SellerOrder.created_at >= since)
            .group_by("d")
            .order_by("d")
        )
    ).all()
    low_stock = await session.scalar(
        select(func.count())
        .select_from(Inventory)
        .join(ProductVariant, ProductVariant.id == Inventory.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(
            ProductVariant.seller_id == seller.id,
            ProductVariant.is_active.is_(True),
            Product.deleted_at.is_(None),
            Inventory.tracking_mode == "tracked",
            Inventory.on_hand - Inventory.reserved <= Inventory.low_stock_threshold,
        )
    )
    open_returns = await session.scalar(
        select(func.count())
        .select_from(ReturnRequest)
        .join(SellerOrder, SellerOrder.id == ReturnRequest.seller_order_id)
        .where(SellerOrder.seller_id == seller.id, ReturnRequest.status.in_(fulfilment.OPEN_RETURN_STATUSES))
    )
    wallet = await session.scalar(select(SellerWallet).where(SellerWallet.seller_id == seller.id))
    return {
        "to_accept": counts.get("awaiting_acceptance", 0),
        "to_ship": sum(counts.get(s, 0) for s in TABS["to_ship"]),
        "in_transit": counts.get("shipped", 0),
        "open_returns": open_returns or 0,
        "low_stock": low_stock or 0,
        "sales_30d_paise": int(sales_30d or 0),
        "orders_30d": orders_30d or 0,
        "daily_sales": [{"date": d.date().isoformat(), "total_paise": int(t or 0)} for d, t in daily],
        "wallet": {
            "pending_paise": wallet.pending_paise if wallet else 0,
            "available_paise": wallet.available_paise if wallet else 0,
            "lifetime_earned_paise": wallet.lifetime_earned_paise if wallet else 0,
            "lifetime_paid_paise": wallet.lifetime_paid_paise if wallet else 0,
        },
    }


@router.get("/finance/wallet", summary="Wallet balances")
async def wallet(seller: ActiveSeller, session: DB):
    w = await wallet_for(session, seller.id)
    await session.commit()
    return {
        "pending_paise": w.pending_paise,
        "available_paise": w.available_paise,
        "lifetime_earned_paise": w.lifetime_earned_paise,
        "lifetime_paid_paise": w.lifetime_paid_paise,
        "return_window_days": await fulfilment.return_window_days(session),
    }


@router.get("/finance/transactions", summary="Wallet ledger")
async def transactions(
    seller: ActiveSeller,
    session: DB,
    params: PageParams = Depends(),
    bucket: str | None = Query(default=None, pattern="^(pending|available)$"),
):
    stmt = (
        select(WalletTransaction, SellerOrder.sub_order_number)
        .join(SellerWallet, SellerWallet.id == WalletTransaction.wallet_id)
        .outerjoin(SellerOrder, SellerOrder.id == WalletTransaction.seller_order_id)
        .where(SellerWallet.seller_id == seller.id)
    )
    if bucket:
        stmt = stmt.where(WalletTransaction.bucket == bucket)
    rows, total = await paginate(session, stmt.order_by(WalletTransaction.id.desc()), params, scalars=False)
    return {
        "items": [
            {
                "id": t.id,
                "type": t.type,
                "bucket": t.bucket,
                "amount_paise": t.amount_paise,
                "balance_after_paise": t.balance_after_paise,
                "description": t.description,
                "seller_order_id": t.seller_order_id,
                "sub_order_number": sub,
                "created_at": t.created_at,
            }
            for t, sub in rows
        ],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


@router.get("/finance/payouts", summary="My payouts")
async def my_payouts(seller: ActiveSeller, session: DB, params: PageParams = Depends()):
    from app.modules.ledger.models import Payout

    rows, total = await paginate(
        session,
        select(Payout).where(Payout.seller_id == seller.id).order_by(Payout.created_at.desc()),
        params,
    )
    return {
        "items": [
            {
                "id": p.id,
                "payout_number": p.payout_number,
                "amount_paise": p.amount_paise,
                "status": p.status,
                "account": p.account_snapshot,
                "utr": p.utr,
                "note": p.note,
                "created_at": p.created_at,
                "paid_at": p.paid_at,
            }
            for p in rows
        ],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }
