"""Imports every module's ORM models so they register on Base.metadata (used by Alembic)."""

from app.modules.cart import models as cart  # noqa: F401
from app.modules.catalog import models as catalog  # noqa: F401
from app.modules.cms import models as cms  # noqa: F401
from app.modules.customers import models as customers  # noqa: F401
from app.modules.identity import models as identity  # noqa: F401
from app.modules.inventory import models as inventory  # noqa: F401
from app.modules.ledger import models as ledger  # noqa: F401
from app.modules.marketplace import models as marketplace  # noqa: F401
from app.modules.messaging import models as messaging  # noqa: F401
from app.modules.notifications import models as notifications  # noqa: F401
from app.modules.orders import models as orders  # noqa: F401
from app.modules.payments import models as payments  # noqa: F401
from app.modules.platform import models as platform  # noqa: F401
from app.modules.promotions import models as promotions  # noqa: F401
from app.modules.reviews import models as reviews  # noqa: F401
from app.modules.sellers import models as sellers  # noqa: F401
from app.modules.shipping import models as shipping  # noqa: F401
