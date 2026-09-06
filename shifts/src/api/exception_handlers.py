"""Домен → HTTP в одном месте. Контрактные 4xx логируются WARNING со структурой «метод путь → статус код»."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError

from sched_services import RedisUnavailable
from sched_services.jwt import TokenInvalid, UpstreamUnavailable
from sched_services.observability import log_fields
from src.exceptions import (
    AlreadyExistsError,
    ChannelRejectedError,
    ChannelUnavailableError,
    DomainValidationError,
    ForbiddenError,
    LoginExistsError,
    NotEligibleError,
    NotFoundError,
    RateLimitedError,
    RuleBlockedError,
    SearchActiveError,
    SeatStateConflictError,
    SeatTakenError,
    ServiceUnavailableError,
    ShiftsError,
    UpstreamUnavailableError,
    WebhookUnauthorizedError,
)

log = logging.getLogger("shifts.api")

STATUS_BY_TYPE: dict[type[ShiftsError], int] = {
    DomainValidationError: 400,
    WebhookUnauthorizedError: 401,
    ForbiddenError: 403,
    NotFoundError: 404,
    SeatStateConflictError: 409,
    SeatTakenError: 409,
    SearchActiveError: 409,
    AlreadyExistsError: 409,
    RuleBlockedError: 409,
    NotEligibleError: 409,
    LoginExistsError: 409,
    RateLimitedError: 429,
    UpstreamUnavailableError: 502,
    ServiceUnavailableError: 503,
    ChannelUnavailableError: 503,
    ChannelRejectedError: 500,
}


def _body(code: str, message: str, details: dict[str, object] | None = None) -> dict[str, object]:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def _log(request: Request, status: int, code: str, message: str) -> None:
    fields = log_fields(event="http_error", method=request.method, path=request.url.path, status=status, code=code)
    if status >= 500:  # noqa: PLR2004  # граница классов статусов
        log.error("%s %s → %s %s %s", request.method, request.url.path, status, code, message, extra=fields)
    else:
        log.warning("%s %s → %s %s %s", request.method, request.url.path, status, code, message, extra=fields)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ShiftsError)
    async def domain_error(request: Request, exc: ShiftsError) -> JSONResponse:
        status = 500
        for cls, code in STATUS_BY_TYPE.items():
            if isinstance(exc, cls):
                status = code
                break
        _log(request, status, exc.code, exc.message)
        headers = {"Retry-After": str(exc.retry_after)} if isinstance(exc, RateLimitedError) else None
        if status == 503:  # noqa: PLR2004  # контракт: инфраструктурная недоступность несёт Retry-After
            headers = {"Retry-After": "5"}
        return JSONResponse(_body(exc.code, exc.message, exc.details), status_code=status, headers=headers)

    @app.exception_handler(TokenInvalid)
    async def token_invalid(request: Request, exc: TokenInvalid) -> JSONResponse:
        _log(request, 401, "TOKEN_INVALID", str(exc))
        return JSONResponse(_body("TOKEN_INVALID", "токен отсутствует или недействителен"), status_code=401)

    @app.exception_handler(UpstreamUnavailable)
    async def jwks_unavailable(request: Request, exc: UpstreamUnavailable) -> JSONResponse:
        _log(request, 502, "UPSTREAM_UNAVAILABLE", str(exc))
        return JSONResponse(_body("UPSTREAM_UNAVAILABLE", "сервис не смог проверить токен"), status_code=502)

    @app.exception_handler(RedisUnavailable)
    async def redis_unavailable(request: Request, exc: RedisUnavailable) -> JSONResponse:
        _log(request, 503, "SERVICE_UNAVAILABLE", str(exc))
        return JSONResponse(
            _body("SERVICE_UNAVAILABLE", "Redis недоступен"), status_code=503, headers={"Retry-After": "5"}
        )

    @app.exception_handler(OperationalError)
    @app.exception_handler(InterfaceError)
    async def db_unavailable(request: Request, exc: Exception) -> JSONResponse:
        _log(request, 503, "SERVICE_UNAVAILABLE", exc.__class__.__name__)
        return JSONResponse(
            _body("SERVICE_UNAVAILABLE", "PostgreSQL недоступен"), status_code=503, headers={"Retry-After": "5"}
        )

    @app.exception_handler(RequestValidationError)
    async def validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        _log(request, 422, "VALIDATION", "request validation failed")
        default = await request_validation_exception_handler(request, exc)
        return JSONResponse(
            _body("VALIDATION", "неверный запрос", {"errors": exc.errors()}), status_code=default.status_code
        )
