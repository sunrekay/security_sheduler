"""Цикл обработки outbox: claim под SKIP LOCKED, обработчик в транзакции организации, повторы с задержкой."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import timedelta
from uuid import UUID

from sched_services import utc_now
from sched_services.observability import log_fields, trace_id_ctx
from src.composition import AppContainer
from src.constants import OUTBOX_MAX_ATTEMPTS, OUTBOX_RETRY_DELAYS_SECONDS
from src.db import dto, models as m
from src.worker.handlers import HANDLERS, UnknownEventError

log = logging.getLogger("shifts.worker")


class OutboxProcessor:
    """Один проход — одна пачка; run() крутит проходы до отмены."""

    def __init__(self, container: AppContainer) -> None:
        self._c = container
        self._semaphore = asyncio.Semaphore(container.settings.worker_concurrency)

    async def claim(self) -> list[m.OutboxEvent]:
        now = utc_now()
        async with self._c.uow(bypass_rls=True) as uow:
            events = await uow.outbox.claim(
                limit=self._c.settings.outbox_batch_size,
                lease=timedelta(seconds=self._c.settings.outbox_lease_seconds),
                now=now,
                max_attempts=OUTBOX_MAX_ATTEMPTS,
            )
            snapshot = [
                m.OutboxEvent(
                    id=ev.id,
                    organization_id=ev.organization_id,
                    event_type=ev.event_type,
                    aggregate_type=ev.aggregate_type,
                    aggregate_id=ev.aggregate_id,
                    payload=dict(ev.payload),
                    attempts=ev.attempts,
                )
                for ev in events
            ]
            pending, age = await uow.outbox.pending_stats(now)
            self._c.metrics.set("shifts_outbox_pending", float(pending))
            self._c.metrics.set("shifts_outbox_oldest_age_seconds", age)
        return snapshot

    async def process_one(self, event: m.OutboxEvent) -> bool:
        """True — обработано. Обработчик и отметка processed_at — в одной транзакции организации."""
        token = trace_id_ctx.set(event.id.hex)
        try:
            handler = HANDLERS.get(event.event_type)
            try:
                if handler is None:
                    raise UnknownEventError(f"unknown event_type {event.event_type}")
                async with self._c.uow(event.organization_id, bypass_rls=event.organization_id is None) as uow:
                    await handler(self._c, uow, dict(event.payload))
                    await uow.outbox.update(
                        event.id, dto.UpdateOutboxEventDTO(processed_at=utc_now(), locked_until=None)
                    )
            except Exception as exc:  # любой сбой обработчика — повтор по расписанию, не падение worker
                await self._fail(event, exc)
                return False
            self._c.metrics.inc("shifts_outbox_processed_total", {"event_type": event.event_type, "outcome": "ok"})
            return True
        finally:
            trace_id_ctx.reset(token)

    async def _fail(self, event: m.OutboxEvent, exc: Exception) -> None:
        attempts = event.attempts + 1
        delay = OUTBOX_RETRY_DELAYS_SECONDS[min(attempts, len(OUTBOX_RETRY_DELAYS_SECONDS)) - 1]
        dead = attempts >= OUTBOX_MAX_ATTEMPTS
        log.warning(
            "outbox handler failed",
            extra=log_fields(
                event=event.event_type, outbox_id=str(event.id), attempts=attempts, error=exc.__class__.__name__
            ),
        )
        async with self._c.uow(bypass_rls=True) as uow:
            await uow.outbox.update(
                event.id,
                dto.UpdateOutboxEventDTO(
                    attempts=attempts,
                    available_at=utc_now() + timedelta(seconds=delay),
                    locked_until=None,
                    last_error=f"{exc.__class__.__name__}: {str(exc)[:200]}",
                ),
            )
        self._c.metrics.inc(
            "shifts_outbox_processed_total", {"event_type": event.event_type, "outcome": "dead" if dead else "retry"}
        )
        if dead:
            self._c.metrics.inc("shifts_outbox_dead_total", {"event_type": event.event_type})

    async def run_once(self) -> int:
        events = await self.claim()

        async def guarded(ev: m.OutboxEvent) -> bool:
            async with self._semaphore:
                return await self.process_one(ev)

        results = await asyncio.gather(*(guarded(ev) for ev in events))
        return sum(1 for r in results if r)

    async def run(self, stop: asyncio.Event) -> None:
        interval = self._c.settings.outbox_poll_interval_ms / 1000
        while not stop.is_set():
            try:
                processed = await self.run_once()
            except Exception:  # PG недоступен: логируем и ждём следующего прохода
                log.exception("outbox pass failed", extra=log_fields(event="outbox_pass_failed"))
                processed = 0
            if processed == 0:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=interval)


def event_ids(events: list[m.OutboxEvent]) -> list[UUID]:
    return [ev.id for ev in events]
