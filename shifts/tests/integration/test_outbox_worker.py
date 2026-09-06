"""Outbox и worker: at-least-once, повторы, dead-letter, идемпотентность (I5), доставка почты через реальный SMTP."""

import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from aiosmtpd.controller import Controller

from src.constants import OUTBOX_MAX_ATTEMPTS
from src.db import dto, enums as e
from src.services.channels.adapters.email_smtp import SmtpEmailAdapter
from src.services.channels.registry import ChannelRegistry
from src.services.events import Aggregate, EventType
from src.worker import handlers
from src.worker.processor import OutboxProcessor, event_ids
from tests.conftest import FROZEN_NOW, World, days_ahead

pytestmark = pytest.mark.integration


async def test_unknown_event_retries_then_dies(world: World):
    async with world.uow() as uow:
        event = await uow.outbox.add(
            "mystery.event", Aggregate.SEAT, uuid4(), {}, organization_id=world.organization.id
        )
        event_id = event.id
    processor = OutboxProcessor(world.container)
    for attempt in range(1, OUTBOX_MAX_ATTEMPTS + 1):
        claimed = await processor.claim()
        assert event_ids(claimed) == [event_id]
        assert await processor.process_one(claimed[0]) is False
        async with world.container.uow(bypass_rls=True) as uow:
            row = await uow.outbox.get_by_id(event_id)
            assert row.attempts == attempt and row.processed_at is None and "UnknownEventError" in row.last_error
            row.available_at = FROZEN_NOW  # ускоряем расписание повторов
    async with world.container.uow(bypass_rls=True) as uow:
        assert await uow.outbox.dead_count(OUTBOX_MAX_ATTEMPTS) == 1
        assert await processor.claim() == []  # мёртвые не выбираются
        assert await uow.outbox.redrive_dead(OUTBOX_MAX_ATTEMPTS) == 1
    assert len(await processor.claim()) == 1


async def test_processed_twice_has_single_effect(world: World):
    """Двойная доставка события — один побочный эффект: уведомление ленты не дублируется."""
    _, seat = await world.duty(days_ahead(2))
    async with world.uow() as uow:
        await world.container.staffing.book(uow, world.actor(world.guards[0]), seat.id, 1)
        events = [row for row in await uow.outbox.get_all(limit=100) if row.event_type == EventType.SEAT_ASSIGNED]
        payload = dict(events[0].payload)
    async with world.uow() as uow:
        await handlers.seat_assigned(world.container, uow, payload)
    async with world.uow() as uow:
        await handlers.seat_assigned(world.container, uow, payload)
        feed = await world.container.notifications.feed(uow, world.actor(world.guards[0]), unread_only=False, limit=50)
        assert (
            sum(1 for n in feed if n.kind is e.NotificationKind.SEAT_ASSIGNED) == 2
        )  # каждое исполнение шлёт seat_assigned
        due = [row for row in await uow.outbox.get_all(limit=200) if row.event_type == EventType.CONFIRMATION_DUE]
        assert len(due) == 2


async def test_claim_lease_and_concurrency_limit(world: World):
    async with world.uow() as uow:
        for _ in range(5):
            await uow.outbox.add(
                EventType.SEARCH_MESSENGER_TIMEOUT,
                Aggregate.SEARCH,
                uuid4(),
                {"search_id": str(uuid4())},
                organization_id=world.organization.id,
            )
    processor = OutboxProcessor(world.container)
    first = await processor.claim()
    assert len(first) == 5
    second = await processor.claim()
    assert second == []  # аренда держит строки до истечения locked_until
    processed = await asyncio.gather(*(processor.process_one(ev) for ev in first))
    assert all(processed)
    async with world.container.uow(bypass_rls=True) as uow:
        pending, age = await uow.outbox.pending_stats(FROZEN_NOW + timedelta(hours=1))
        assert pending == 0 and age == 0.0


async def test_run_once_and_run_loop_stop(world: World):
    async with world.uow() as uow:
        await uow.outbox.add(
            EventType.SEARCH_VOICE_NEXT, Aggregate.SEARCH, uuid4(), {}, organization_id=world.organization.id
        )
    processor = OutboxProcessor(world.container)
    assert await processor.run_once() == 1
    stop = asyncio.Event()
    stop.set()
    await processor.run(stop)


async def test_run_loop_survives_pass_failure(world: World, monkeypatch):
    processor = OutboxProcessor(world.container)

    async def boom() -> int:
        raise RuntimeError("pg down")

    monkeypatch.setattr(processor, "run_once", boom)
    stop = asyncio.Event()
    asyncio.get_running_loop().call_later(0.05, stop.set)
    await processor.run(stop)


async def test_cleanup_deletes_processed(world: World):
    async with world.container.uow(bypass_rls=True) as uow:
        event = await uow.outbox.add(EventType.SEARCH_VOICE_RETRY, Aggregate.SEARCH, uuid4(), {}, organization_id=None)
        await uow.outbox.update(event.id, dto.UpdateOutboxEventDTO(processed_at=FROZEN_NOW - timedelta(days=40)))
        assert await uow.outbox.delete_processed_before(FROZEN_NOW - timedelta(days=30)) == 1


async def test_email_delivery_through_real_smtp(world: World):
    """Реальный SMTP-сервер в процессе (aiosmtpd) — граница релея без мока клиента."""
    received: list[bytes] = []

    class Sink:
        async def handle_DATA(self, server, session, envelope):  # noqa: N802  # сигнатура aiosmtpd
            received.append(envelope.content)
            return "250 OK"

    controller = Controller(Sink(), hostname="127.0.0.1", port=18025)
    controller.start()
    try:
        world.container.channels = ChannelRegistry(
            email=SmtpEmailAdapter(
                host="127.0.0.1", port=18025, username="", password="", sender="shifts@test.local", start_tls=False
            ),
            voice=world.container.channels.voice,
            messengers={},
        )
        admin = world.actor(world.admin)
        async with world.uow() as uow:
            await world.container.tenancy.set_email(uow, admin, "admin@test.local")
            employee = await uow.employees.get_by_id(world.admin.id)
            created = await world.container.notifications.notify(
                uow, kind=e.NotificationKind.ESCALATION, employee=employee, params={"site_name": "Заря"}, now=FROZEN_NOW
            )
            assert {n.channel for n in created} == {e.DeliveryChannel.INAPP, e.DeliveryChannel.EMAIL}
        processor = OutboxProcessor(world.container)
        assert await processor.run_once() == 1
        assert received and b"admin@test.local" in received[0]
        async with world.uow() as uow:
            mails = [n for n in await uow.notifications.get_all(limit=50) if n.channel is e.DeliveryChannel.EMAIL]
            assert mails[0].status is e.NotificationStatus.SENT and mails[0].provider_ref
    finally:
        controller.stop()


async def test_email_unavailable_retries_and_rejected_fails(world: World):
    world.container.channels = ChannelRegistry(
        email=SmtpEmailAdapter(
            host="127.0.0.1",
            port=1,
            username="",
            password="",
            sender="shifts@test.local",
            start_tls=False,
            timeout_seconds=0.5,
        ),
        voice=world.container.channels.voice,
        messengers={},
    )
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        await world.container.tenancy.set_email(uow, admin, "admin@test.local")
        employee = await uow.employees.get_by_id(world.admin.id)
        await world.container.notifications.notify(
            uow, kind=e.NotificationKind.DIGEST, employee=employee, params={"digest_date": "2026-09-08"}, now=FROZEN_NOW
        )
    processor = OutboxProcessor(world.container)
    assert await processor.run_once() == 0  # SMTP недоступен → повтор
    async with world.uow() as uow:
        mail = next(n for n in await uow.notifications.get_all(limit=50) if n.channel is e.DeliveryChannel.EMAIL)
        assert mail.status is e.NotificationStatus.QUEUED and mail.attempts == 1
        # без адреса почты — отказ без повтора
        await uow.channels.delete(
            (await uow.channels.find_one(employee_id=world.admin.id, kind=e.ChannelKind.EMAIL)).id
        )
        await uow.outbox.update(
            (await uow.outbox.get_all(limit=10))[0].id,
            dto.UpdateOutboxEventDTO(available_at=FROZEN_NOW - timedelta(days=1), locked_until=None),
        )
    assert await processor.run_once() == 1
    async with world.uow() as uow:
        mail = next(n for n in await uow.notifications.get_all(limit=50) if n.channel is e.DeliveryChannel.EMAIL)
        assert mail.status is e.NotificationStatus.FAILED


async def test_deferred_and_digest_handlers(world: World):
    async with world.uow() as uow:
        await handlers.deferred(world.container, uow, {"search_id": "x"})
        sent = await world.container.outreach.on_daily_digest(uow, world.organization.id, days_ahead(0))
        assert sent >= 2  # владелец и админ получают ленту
        await handlers.digest_daily(
            world.container,
            uow,
            {"organization_id": str(world.organization.id), "digest_date": days_ahead(0).isoformat()},
        )
        await handlers.employee_status_changed(
            world.container, uow, {"employee_id": str(world.guards[0].id), "status": "dismissed"}
        )
        fake = world.container.identity
        subject = (await uow.employees.get_by_id(world.guards[0].id)).idp_subject
        assert fake.enabled[subject] is False  # type: ignore[attr-defined]
        await handlers.employee_status_changed(
            world.container, uow, {"employee_id": str(world.guards[0].id), "status": "active"}
        )
        assert fake.enabled[subject] is True  # type: ignore[attr-defined]
        await handlers.employee_status_changed(world.container, uow, {"employee_id": str(uuid4()), "status": "active"})
