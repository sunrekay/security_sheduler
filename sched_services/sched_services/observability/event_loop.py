"""Лаг event loop: фоновая корутина меряет опоздание планировщика. Высокий лаг — loop залип."""

from __future__ import annotations

import asyncio
import contextlib

from sched_services.observability.metrics import MetricKind, MetricSpec, MetricsRecorder

EVENT_LOOP_LAG_SPEC = MetricSpec(
    name="sched_event_loop_lag_seconds",
    kind=MetricKind.HISTOGRAM,
    help="Опоздание планировщика event loop относительно запрошенного сна",
    buckets=(0.001, 0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
)


class EventLoopLagMonitor:
    """Стартует в lifespan, закрывается в aclose(); идемпотентен."""

    def __init__(self, metrics: MetricsRecorder, *, interval_seconds: float = 0.5) -> None:
        self._metrics = metrics
        self._interval = interval_seconds
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="event-loop-lag-monitor")

    async def measure_once(self) -> float:
        loop = asyncio.get_running_loop()
        started = loop.time()
        await asyncio.sleep(self._interval)
        lag = max(0.0, loop.time() - started - self._interval)
        self._metrics.observe(EVENT_LOOP_LAG_SPEC.name, lag)
        return lag

    async def _run(self) -> None:
        while True:
            await self.measure_once()

    async def aclose(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None
