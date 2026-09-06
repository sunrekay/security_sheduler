"""Состояние процесса. /metrics — только внутренняя сеть (закрыт на edge)."""

from __future__ import annotations

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse

from src.api.dependencies import Container

router = APIRouter(tags=["health"])


@router.get("/health", include_in_schema=False)
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready", include_in_schema=False)
async def ready(container: Container) -> JSONResponse:
    """PostgreSQL обязателен; Redis в готовность не входит, только в метрику."""
    db_ok = await container.db.ping()
    redis_ok = await container.redis.ping()
    container.metrics.set("shifts_redis_up", 1.0 if redis_ok else 0.0)
    in_use, size = container.db.pool_status()
    container.metrics.set("shifts_db_pool_in_use", float(in_use))
    container.metrics.set("shifts_db_pool_size", float(size))
    status = 200 if db_ok else 503
    return JSONResponse({"postgres": db_ok, "redis": redis_ok}, status_code=status)


@router.get("/metrics", include_in_schema=False)
async def metrics(container: Container) -> Response:
    from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, generate_latest

    registry = getattr(container.metrics, "registry", None) or REGISTRY
    return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)
