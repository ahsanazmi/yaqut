from fastapi import APIRouter

from app.api import health
from app.modules.admin import finance as admin_finance
from app.modules.admin import orders as admin_orders
from app.modules.admin import platform as admin_platform
from app.modules.admin import reports as admin_reports
from app.modules.admin import users as admin_users
from app.modules.cart import router as cart
from app.modules.catalog import public as catalog_public
from app.modules.catalog import router as catalog
from app.modules.cms import router as cms
from app.modules.customers import router as customers
from app.modules.identity.router import router as auth_router
from app.modules.marketplace import router as marketplace
from app.modules.messaging import router as messaging
from app.modules.notifications.router import router as notifications_router
from app.modules.orders import router as orders
from app.modules.orders import seller_router as seller_orders
from app.modules.payments import router as payments
from app.modules.reviews import router as reviews
from app.modules.sellers import router as sellers

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth_router)
api_router.include_router(sellers.router)
api_router.include_router(sellers.public_router)
api_router.include_router(sellers.admin_router)
api_router.include_router(catalog.seller_router)
api_router.include_router(catalog.admin_router)
api_router.include_router(catalog.public_router)
api_router.include_router(notifications_router)
api_router.include_router(catalog_public.router)
api_router.include_router(cart.router)
api_router.include_router(cart.wishlist_router)
api_router.include_router(customers.router)
api_router.include_router(orders.checkout_router)
api_router.include_router(orders.orders_router)
api_router.include_router(payments.router)
api_router.include_router(orders.returns_router)
api_router.include_router(seller_orders.router)
api_router.include_router(cms.public_router)
api_router.include_router(cms.admin_router)
api_router.include_router(admin_finance.router)
api_router.include_router(admin_orders.router)
api_router.include_router(admin_users.router)
api_router.include_router(admin_platform.router)
api_router.include_router(admin_reports.router)
api_router.include_router(admin_reports.seller_router)
api_router.include_router(marketplace.seller_router)
api_router.include_router(marketplace.admin_router)
api_router.include_router(reviews.public_router)
api_router.include_router(reviews.account_router)
api_router.include_router(reviews.seller_router)
api_router.include_router(reviews.admin_router)
api_router.include_router(messaging.account_router)
api_router.include_router(messaging.seller_router)
api_router.include_router(messaging.admin_router)
