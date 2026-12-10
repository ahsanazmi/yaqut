"""Domain event handlers. Imported by the relay so every module's handlers register."""

import app.modules.marketplace.handlers  # noqa: E402,F401
import app.modules.orders.handlers  # noqa: E402,F401
import app.modules.reviews.handlers  # noqa: E402,F401
from app.modules.notifications import handlers as _notification_handlers  # noqa: F401
