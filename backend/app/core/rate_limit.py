"""Redis fixed-window rate limiting as a FastAPI dependency."""

from fastapi import Request

from app.core.config import settings
from app.core.errors import RateLimited
from app.core.logging import get_logger
from app.core.redis import redis_client

log = get_logger(__name__)


def client_ip(request: Request) -> str:
    # Behind Caddy, X-Forwarded-For is set by the proxy; take the left-most address.
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(name: str, limit: int, window_seconds: int):
    """Allow `limit` requests per `window_seconds` per client IP for this route."""

    async def _dep(request: Request) -> None:
        if settings.environment == "test":
            return
        key = f"rl:{name}:{client_ip(request)}"
        try:
            count = await redis_client.incr(key)
            if count == 1:
                await redis_client.expire(key, window_seconds)
        except Exception:  # Redis down: fail open but log, so auth keeps working.
            log.warning("rate_limit_unavailable", extra={"limiter": name})
            return
        if count > limit:
            raise RateLimited(f"Too many attempts. Try again in {window_seconds} seconds.")

    return _dep
