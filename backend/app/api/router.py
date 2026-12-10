from fastapi import APIRouter

from app.api import health
from app.modules.catalog import router as catalog
from app.modules.identity.router import router as auth_router
from app.modules.notifications.router import router as notifications_router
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
