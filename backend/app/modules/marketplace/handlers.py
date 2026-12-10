"""Marketplace reactions to domain events (registered via app.events.handlers)."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.events.bus import on
from app.modules.identity.models import User
from app.modules.marketplace import service
from app.modules.marketplace.models import MarketplaceAccount, MarketplaceListing, MarketplaceOrder
from app.modules.notifications.service import deliver_email, notify
from app.modules.platform.models import OutboxEvent

SITE = settings.public_site_url.rstrip("/")


@on("inventory.changed")
async def push_inventory(session: AsyncSession, event: OutboxEvent) -> None:
    """Every stock change (web sale, external sale, seller edit, return) re-pushes the sellable
    quantity to each synced listing of that variant. Queued pushes coalesce per listing."""
    variant_id = uuid.UUID(str(event.payload["variant_id"]))
    listings = (
        await session.execute(
            select(MarketplaceListing.id, MarketplaceListing.account_id).where(
                MarketplaceListing.variant_id == variant_id,
                MarketplaceListing.status.in_(service.SYNCED_LISTING),
            )
        )
    ).all()
    for listing_id, account_id in listings:
        await service.enqueue(session, account_id, "inventory", listing_id=listing_id, coalesce=True)


async def _order_context(session: AsyncSession, order_id: str):
    order = await session.get(MarketplaceOrder, uuid.UUID(order_id))
    if order is None:
        return None, None, None
    account = await session.get(MarketplaceAccount, order.account_id)
    user_id = await service.seller_user_id(session, order.seller_id)
    user = await session.get(User, user_id) if user_id else None
    return order, account, user


@on("marketplace.oversell_conflict")
async def oversell_conflict(session: AsyncSession, event: OutboxEvent) -> None:
    order, account, seller = await _order_context(session, event.payload["order_id"])
    if order is None or order.status != "conflict":
        return
    title = f"Action needed: {account.display_name} order {order.external_order_id}"
    if seller:
        notify(
            session,
            seller.id,
            "marketplace.conflict",
            title,
            order.conflict_reason or "",
            "/seller/marketplaces?tab=orders",
        )
        await deliver_email(
            session,
            user_id=seller.id,
            to=seller.email,
            template="marketplace_conflict",
            subject=title,
            title="An external order could not be reserved",
            paragraphs=[
                order.conflict_reason or "",
                "Restock the item and retry, or cancel the order on the marketplace "
                "so the buyer is refunded promptly.",
            ],
            cta=("Resolve the order", f"{SITE}/seller/marketplaces?tab=orders"),
        )
    for admin in await service.staff_with_permission(session, "marketplace:manage"):
        notify(
            session,
            admin.id,
            "marketplace.conflict",
            title,
            order.conflict_reason or "",
            "/admin/marketplaces?tab=conflicts",
        )


@on("marketplace.order_imported")
async def order_imported(session: AsyncSession, event: OutboxEvent) -> None:
    order, account, seller = await _order_context(session, event.payload["order_id"])
    if order is None or seller is None:
        return
    notify(
        session,
        seller.id,
        "marketplace.order",
        f"New {account.display_name} order {order.external_order_id}",
        "Stock has been reserved. Ship it and add tracking in Marketplaces.",
        "/seller/marketplaces?tab=orders",
    )
