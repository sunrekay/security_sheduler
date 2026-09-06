"""FastAPI-приложение: lifespan собирает AppContainer, middleware ведёт trace_id и RED-метрики."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response

from sched_services.observability import new_trace_id, trace_id_ctx
from src.api.exception_handlers import register_exception_handlers
from src.api.routers import all_routers
from src.composition import AppContainer
from src.constants import API_PREFIX

STATUS_CLASSES = {1: "1xx", 2: "2xx", 3: "3xx", 4: "4xx", 5: "5xx"}


def create_app(container: AppContainer | None = None) -> FastAPI:
    """container передаётся тестами; в проде собирается в lifespan."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        built = container or await AppContainer.build()
        built.start_monitors()
        app.state.container = built
        app.state.token_verifier = built.token_verifier
        try:
            yield
        finally:
            if container is None:
                await built.aclose()

    app = FastAPI(title="shifts", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None)
    register_exception_handlers(app)
    for router in all_routers():
        app.include_router(router, prefix=API_PREFIX)

    @app.middleware("http")
    async def observe(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        trace_id = request.headers.get("X-Request-Id") or new_trace_id()
        token = trace_id_ctx.set(trace_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            trace_id_ctx.reset(token)
        route = request.scope.get("route")
        route_path = getattr(route, "path", "unmatched")
        metrics = getattr(request.app.state, "container", None)
        if metrics is not None:
            metrics.metrics.inc(
                "shifts_http_requests_total",
                {
                    "method": request.method,
                    "route": route_path,
                    "status_class": STATUS_CLASSES.get(response.status_code // 100, "5xx"),
                },
            )
            metrics.metrics.observe(
                "shifts_http_request_duration_seconds", time.perf_counter() - started, {"route": route_path}
            )
        response.headers["X-Request-Id"] = trace_id
        return response

    return app
