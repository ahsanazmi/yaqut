"""Application errors rendered as RFC 9457 problem+json responses."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger, request_id_var

log = get_logger(__name__)


class AppError(Exception):
    status_code = 400
    code = "bad_request"
    title = "Bad request"

    def __init__(self, detail: str | None = None, *, code: str | None = None, extra: dict | None = None):
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        if code:
            self.code = code
        self.extra = extra or {}


class NotFound(AppError):
    status_code, code, title = 404, "not_found", "Not found"


class Unauthorized(AppError):
    status_code, code, title = 401, "unauthorized", "Authentication required"


class Forbidden(AppError):
    status_code, code, title = 403, "forbidden", "You do not have permission to do this"


class Conflict(AppError):
    status_code, code, title = 409, "conflict", "Conflict"


class ValidationFailed(AppError):
    status_code, code, title = 422, "validation_failed", "Validation failed"


class RateLimited(AppError):
    status_code, code, title = 429, "rate_limited", "Too many requests"


class ServiceUnavailable(AppError):
    status_code, code, title = 503, "service_unavailable", "Service unavailable"


def _problem(status: int, code: str, title: str, detail: Any, **extra: Any) -> JSONResponse:
    body = {"type": "about:blank", "status": status, "code": code, "title": title, "detail": detail}
    body["request_id"] = request_id_var.get()
    body.update(extra)
    return JSONResponse(body, status_code=status, media_type="application/problem+json")


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return _problem(exc.status_code, exc.code, exc.title, exc.detail, **exc.extra)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": list(e.get("loc", [])), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()
        ]
        return _problem(422, "validation_failed", "Validation failed", "Invalid request", errors=errors)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _problem(exc.status_code, "http_error", str(exc.detail), exc.detail)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled_error", exc_info=exc)
        return _problem(500, "internal_error", "Internal server error", "Something went wrong")
