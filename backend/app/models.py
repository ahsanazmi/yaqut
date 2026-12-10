"""Imports every module's ORM models so they register on Base.metadata (used by Alembic)."""

from app.modules.identity import models as identity  # noqa: F401
from app.modules.notifications import models as notifications  # noqa: F401
from app.modules.platform import models as platform  # noqa: F401
