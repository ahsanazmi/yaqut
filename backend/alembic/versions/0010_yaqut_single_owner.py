"""YAQUT: single-owner D2C store (remove the multi-vendor marketplace)

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-12

YAQUT owns its stock and sells directly. This migration:

* carries order-level data off `seller_orders` (fulfilment timestamps, shipments, conversations)
  before dropping it;
* drops every seller, wallet/ledger, payout, commission and marketplace-channel table and every
  `seller_id` column;
* maps old order statuses onto the D2C lifecycle and product review states onto draft;
* turns seller review replies into YAQUT replies and seller messages into staff messages;
* removes marketplace permissions and the `seller` role, adds `inventory:manage`;
* sets up the seven launch categories.

The marketplace code is archived in git tag `marketplace-v1`. This migration is one-way.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _in(col: str, values: Sequence[str]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


ORDER_STATUSES = (
    "pending_payment", "confirmed", "processing", "packed", "ready_for_dispatch",
    "shipped", "out_for_delivery", "delivered", "cancelled", "returned",
)
PRODUCT_STATUSES = ("draft", "active", "inactive", "archived")
STOCK_DISPLAY = ("hidden", "in_stock_only", "low_stock", "exact")
MOVEMENT_REASONS = (
    "initial", "manual_adjust", "stock_count", "reserve", "release", "expire",
    "commit_sale", "return_restock", "correction",
)

DROPPED_PERMISSIONS = (
    "sellers:read", "sellers:approve", "sellers:manage", "payouts:manage",
    "commissions:manage", "marketplace:manage", "products:moderate",
)

# slug, name, sort order. Existing rows with the same slug are kept and renamed.
CATEGORIES = [
    ("arabic-calligraphy", "Arabic Calligraphy", 1, None),
    ("islamic-calligraphy", "Islamic Calligraphy", 2, None),
    ("urdu-calligraphy", "Urdu Calligraphy", 3, None),
    ("quranic-calligraphy", "Quranic Calligraphy", 4, None),
    ("wooden-calligraphy", "Wooden Calligraphy", 5, None),
    ("canvas-artwork", "Canvas Artwork", 6, "canvas-calligraphy"),
    ("customised-calligraphy-gifts", "Customised Calligraphy Gifts", 7, "customized-calligraphy"),
]


def upgrade() -> None:
    x = op.execute

    # ------------------------------------------------------------ orders: carry data off seller_orders
    for col in ("processing_at", "packed_at", "shipped_at", "delivered_at"):
        op.add_column("orders", sa.Column(col, sa.DateTime(timezone=True), nullable=True))
    op.add_column("orders", sa.Column("internal_note", sa.Text(), nullable=True))
    x("""
        UPDATE orders o SET
            processing_at = s.accepted_at, shipped_at = s.shipped_at, delivered_at = s.delivered_at
        FROM (SELECT order_id, min(accepted_at) AS accepted_at, max(shipped_at) AS shipped_at,
                     max(delivered_at) AS delivered_at
              FROM seller_orders GROUP BY order_id) s
        WHERE s.order_id = o.id
    """)
    op.drop_constraint(op.f("ck_orders_status"), "orders", type_="check")
    x("UPDATE orders SET status = 'confirmed' WHERE status = 'placed'")
    x("UPDATE orders SET status = 'processing' WHERE status = 'partially_shipped'")
    x("UPDATE orders SET status = 'shipped' WHERE status = 'partially_delivered'")
    x("UPDATE orders SET status = 'delivered' WHERE status = 'completed'")
    op.create_check_constraint(op.f("ck_orders_status"), "orders", _in("status", ORDER_STATUSES))

    op.add_column("order_items", sa.Column("unit_cost_paise", sa.BigInteger(), nullable=True))

    # shipments belong to the order now
    op.add_column("shipments", sa.Column("order_id", sa.UUID(), nullable=True))
    x("UPDATE shipments sh SET order_id = s.order_id FROM seller_orders s WHERE s.id = sh.seller_order_id")
    op.alter_column("shipments", "order_id", nullable=False)
    op.create_index(op.f("ix_shipments_order_id"), "shipments", ["order_id"])
    op.create_foreign_key(
        op.f("fk_shipments_order_id_orders"), "shipments", "orders", ["order_id"], ["id"], ondelete="CASCADE"
    )

    # returns: seller note becomes the staff note
    op.add_column("return_requests", sa.Column("staff_note", sa.String(length=500), nullable=True))
    x("UPDATE return_requests SET staff_note = seller_note")
    op.create_index(op.f("ix_return_requests_status"), "return_requests", ["status", "created_at"])

    # conversations become customer <-> YAQUT support threads
    op.add_column("conversations", sa.Column("order_id", sa.UUID(), nullable=True))
    op.add_column(
        "conversations", sa.Column("staff_unread", sa.Integer(), nullable=False, server_default="0")
    )
    op.alter_column("conversations", "staff_unread", server_default=None)
    x("""
        UPDATE conversations c SET order_id = s.order_id
        FROM seller_orders s WHERE s.id = c.seller_order_id
    """)
    x("UPDATE conversations SET staff_unread = seller_unread")
    op.create_foreign_key(
        op.f("fk_conversations_order_id_orders"), "conversations", "orders", ["order_id"], ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_conversations_status"), "conversations", ["status", "last_message_at"])
    op.drop_constraint(op.f("ck_messages_sender_role"), "messages", type_="check")
    x("UPDATE messages SET sender_role = 'staff' WHERE sender_role IN ('seller', 'admin')")
    op.create_check_constraint(op.f("ck_messages_sender_role"), "messages", _in("sender_role", ("customer", "staff")))

    # reviews: seller replies become YAQUT replies
    op.add_column("product_reviews", sa.Column("reply", sa.Text(), nullable=True))
    op.add_column("product_reviews", sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("product_reviews", sa.Column("replied_by", sa.UUID(), nullable=True))
    x("UPDATE product_reviews SET reply = seller_reply, replied_at = seller_replied_at")
    op.create_foreign_key(
        op.f("fk_product_reviews_replied_by_users"), "product_reviews", "users", ["replied_by"], ["id"],
        ondelete="SET NULL",
    )

    # ------------------------------------------------------------ catalogue
    op.add_column("products", sa.Column("care_instructions", sa.Text(), nullable=True))
    op.add_column("products", sa.Column("shipping_note", sa.String(length=300), nullable=True))
    op.add_column(
        "products",
        sa.Column("stock_display", sa.String(length=16), nullable=False, server_default="low_stock"),
    )
    op.alter_column("products", "stock_display", server_default=None)
    op.create_check_constraint(op.f("ck_products_stock_display"), "products", _in("stock_display", STOCK_DISPLAY))
    op.add_column("products", sa.Column("seo_title", sa.String(length=160), nullable=True))
    op.add_column("products", sa.Column("seo_description", sa.String(length=320), nullable=True))
    op.drop_constraint(op.f("ck_products_status"), "products", type_="check")
    x("UPDATE products SET status = 'draft' WHERE status IN ('pending_review', 'rejected')")
    op.create_check_constraint(op.f("ck_products_status"), "products", _in("status", PRODUCT_STATUSES))

    # SKUs were unique per seller; YAQUT needs them unique store-wide. Suffix any clashes.
    x("""
        UPDATE product_variants v SET sku = v.sku || '-' || substr(v.id::text, 1, 4)
        FROM (SELECT id, row_number() OVER (PARTITION BY sku ORDER BY created_at, id) AS n
              FROM product_variants) d
        WHERE d.id = v.id AND d.n > 1
    """)
    op.drop_constraint(op.f("uq_product_variants_seller_sku"), "product_variants", type_="unique")
    op.create_unique_constraint(op.f("uq_product_variants_sku"), "product_variants", ["sku"])

    op.drop_constraint(op.f("ck_inventory_movements_reason"), "inventory_movements", type_="check")
    op.create_check_constraint(
        op.f("ck_inventory_movements_reason"), "inventory_movements", _in("reason", MOVEMENT_REASONS)
    )
    op.drop_column("inventory", "channel_buffer")
    op.drop_column("messages", "redacted")

    # ------------------------------------------------------------ drop seller columns
    op.drop_index(op.f("ix_products_seller_status"), table_name="products")
    op.drop_column("products", "seller_id")
    op.drop_column("products", "moderation_note")
    op.drop_column("product_variants", "seller_id")
    op.drop_index(op.f("ix_product_reviews_seller_id"), table_name="product_reviews")
    for col in ("seller_id", "seller_reply", "seller_replied_at"):
        op.drop_column("product_reviews", col)
    op.drop_index(op.f("ix_coupons_seller_id"), table_name="coupons")
    op.drop_constraint(op.f("ck_coupons_seller_owner"), "coupons", type_="check")
    op.drop_constraint(op.f("ck_coupons_owner_type"), "coupons", type_="check")
    x("DELETE FROM coupon_redemptions WHERE coupon_id IN (SELECT id FROM coupons WHERE owner_type = 'seller')")
    x("DELETE FROM coupons WHERE owner_type = 'seller'")
    op.drop_column("coupons", "seller_id")
    op.drop_column("coupons", "owner_type")
    op.drop_index(op.f("ix_conversations_seller"), table_name="conversations")
    for col in ("seller_id", "seller_order_id", "seller_unread"):
        op.drop_column("conversations", col)
    op.drop_index(op.f("ix_order_items_seller_order_id"), table_name="order_items")
    for col in ("seller_order_id", "seller_discount_paise", "commission_paise"):
        op.drop_column("order_items", col)
    op.drop_column("order_status_history", "seller_order_id")
    op.drop_index(op.f("ix_refunds_seller_order_id"), table_name="refunds")
    op.drop_column("refunds", "seller_order_id")
    op.drop_index(op.f("ix_return_requests_seller_status"), table_name="return_requests")
    op.drop_column("return_requests", "seller_order_id")
    op.drop_column("return_requests", "seller_note")
    op.drop_index(op.f("ix_shipments_seller_order_id"), table_name="shipments")
    op.drop_column("shipments", "seller_order_id")
    x("UPDATE order_status_history SET actor_role = 'staff' WHERE actor_role IN ('seller', 'admin')")

    # ------------------------------------------------------------ drop marketplace, ledger and seller tables
    for table in (
        "marketplace_sync_logs", "marketplace_sync_jobs", "marketplace_sandbox_orders",
        "marketplace_order_items", "marketplace_orders", "marketplace_listings",
        "marketplace_category_mappings", "marketplace_accounts", "marketplaces",
        "wallet_transactions", "seller_wallets", "payouts", "commission_rules", "seller_orders",
        "seller_documents", "seller_payout_accounts", "seller_stores", "seller_profiles",
    ):
        op.drop_table(table)

    # ------------------------------------------------------------ settings, roles and permissions
    x("DELETE FROM website_settings WHERE key IN ('commission', 'payouts')")
    x("""
        UPDATE website_settings
        SET value = (value - 'tcs_rate_bps' - 'tds_rate_bps') || '{"gstin": ""}'::jsonb
        WHERE key = 'tax'
    """)
    x("UPDATE website_settings SET value = value - 'auto_cancel_unaccepted_hours' WHERE key = 'orders'")
    x(f"DELETE FROM permissions WHERE {_in('code', DROPPED_PERMISSIONS)}")
    x("DELETE FROM roles WHERE code = 'seller'")
    x("INSERT INTO permissions (code, description) VALUES "
      "('inventory:manage', 'Adjust stock, record counts and damaged stock')")
    x("UPDATE roles SET code = 'catalog_manager', name = 'Catalogue manager' WHERE code = 'catalog_moderator'")
    x("""
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT r.id, p.id FROM roles r, permissions p
        WHERE r.code IN ('admin', 'catalog_manager') AND p.code = 'inventory:manage'
        ON CONFLICT DO NOTHING
    """)

    # ------------------------------------------------------------ the seven launch categories
    for slug, name, sort, old_slug in CATEGORIES:
        if old_slug:
            x(sa.text("UPDATE categories SET slug = :slug WHERE slug = :old AND NOT EXISTS "
                      "(SELECT 1 FROM categories WHERE slug = :slug)").bindparams(slug=slug, old=old_slug))
        x(sa.text("""
            INSERT INTO categories (slug, name, sort_order, is_active)
            VALUES (:slug, :name, :sort, true)
            ON CONFLICT (slug) DO UPDATE SET name = :name, sort_order = :sort, is_active = true,
                                             parent_id = NULL
        """).bindparams(slug=slug, name=name, sort=sort))
    keep = [c[0] for c in CATEGORIES]
    # Remove other categories when nothing uses them; otherwise hide them for the owner to tidy up.
    x(f"""
        DELETE FROM categories c WHERE {_in('c.slug', keep).replace('c.slug IN', 'c.slug NOT IN')}
          AND NOT EXISTS (SELECT 1 FROM products p WHERE p.category_id = c.id)
          AND NOT EXISTS (SELECT 1 FROM categories k WHERE k.parent_id = c.id)
    """)
    x(f"UPDATE categories SET is_active = false WHERE {_in('slug', keep).replace('slug IN', 'slug NOT IN')}")


def downgrade() -> None:
    raise NotImplementedError(
        "0010 removes the multi-vendor marketplace and is one-way. Restore from a backup taken "
        "before upgrading, or check out tag marketplace-v1 against a fresh database."
    )
