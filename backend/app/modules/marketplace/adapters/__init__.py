"""Adapter registry. Only adapters listed here can be connected; everything else is shown as
'awaiting API access' in the UI. Add a real adapter only after its official API access exists."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.marketplace.adapters.base import MarketplaceAdapter
from app.modules.marketplace.adapters.sandbox import SandboxAdapter

ADAPTERS: dict[str, type[MarketplaceAdapter]] = {SandboxAdapter.key: SandboxAdapter}


def adapter_class(key: str | None) -> type[MarketplaceAdapter] | None:
    return ADAPTERS.get(key or "")


def get_adapter(key: str | None, session: AsyncSession) -> MarketplaceAdapter:
    cls = adapter_class(key)
    if cls is None:
        raise LookupError(f"No adapter registered for {key!r}")
    return cls(session)
