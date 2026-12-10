"""Test harness.

Runs against a real PostgreSQL database (`calligraphy_test`, created by docker compose's
init script). The schema is rebuilt from Alembic migrations once per session so migrations
themselves are exercised. Tests isolate by creating unique data (emails, slugs) rather
than truncating, which keeps migration-seeded reference data (roles, categories) intact.
"""

import os
import uuid

os.environ["ENVIRONMENT"] = "test"
os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://calligraphy:calligraphy@localhost:5433/calligraphy_test"
)
os.environ["EMAIL_BACKEND"] = "console"
os.environ["MARKETPLACE_SANDBOX_LATENCY_MS"] = "0"

import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from alembic import command  # noqa: E402
from app.core.config import settings  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    sync_url = settings.database_url.replace("+asyncpg", "+psycopg")
    eng = create_engine(sync_url, isolation_level="AUTOCOMMIT")
    with eng.connect() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    eng.dispose()
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "alembic"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture
async def client():
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.com"


from tests.checkout_helpers import rzp  # noqa: E402,F401  (fixture: fake Razorpay)
