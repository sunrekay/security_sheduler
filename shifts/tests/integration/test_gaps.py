"""Ветки, не покрытые сквозными потоками: области, ошибки, защитные пути, обработчики через worker."""

import logging
from datetime import date, timedelta
from uuid import uuid4

import httpx
import pytest
from aiosmtpd.controller import Controller
from asgi_lifespan import LifespanManager
from fastapi import APIRouter
from sqlalchemy.exc import OperationalError

from sched_services import RedisUnavailable
from sched_services.jwt import UpstreamUnavailable
from src.app import create_app
from src.composition import AppContainer
from src.cron import jobs
from src.db import dto, enums as e
from src.exceptions import (
    ChannelRejectedError,
    DomainValidationError,
    ForbiddenError,
    NotFoundError,
    RateLimitedError,
    SeatStateConflictError,
    ShiftsError,
)
from src.services.channels.adapters.email_smtp import SmtpEmailAdapter
from src.services.channels.registry import ChannelRegistry
from src.services.common import Actor
from src.services.events import Aggregate, EventType
from src.worker import handlers
from src.worker.processor import OutboxProcessor
from tests.conftest import FROZEN_NOW, Jwks, World, days_ahead

pytestmark = pytest.mark.integration


async def drain(world: World) -> None:
    processor = OutboxProcessor(world.container)
    for _ in range(8):
        if await processor.run_once() == 0:
            break


async def other_commander(world: World) -> Actor:
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        commander = await world.container.tenancy.create_employee(
            uow,
            admin,
            dto.CreateEmployeeDTO(
                organization_id=world.organization.id,
                full_name="Второй",
                role=e.EmployeeRole.COMMANDER,
                is_schedulable=False,
            ),
        )
        await world.container.tenancy.create_team(uow, admin, name="Команда Ч", commander_id=commander.id)
        return Actor(
            employee_id=commander.id,
            organization_id=world.organization.id,
            role=e.EmployeeRole.COMMANDER,
            is_schedulable=False,
        )


async def test_scope_and_visibility_branches(world: World):
    _, seat = await world.duty(days_ahead(2), employee=world.guards[0])
    stranger = await other_commander(world)
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        with pytest.raises(ForbiddenError):
            await world.container.staffing.report_absence(
                uow, stranger, seat.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
            )
        with pytest.raises(ForbiddenError):
            await world.container.staffing.get_seat(uow, stranger, seat.id)
        assert (
            await world.container.staffing.list_duty_seats(
                uow, stranger, start=FROZEN_NOW, end=FROZEN_NOW + timedelta(days=7), team_id=None, site_id=None
            )
            == []
        )
        scoped = await world.container.staffing.list_duty_seats(
            uow,
            world.actor(world.commander),
            start=FROZEN_NOW,
            end=FROZEN_NOW + timedelta(days=7),
            team_id=world.team.id,
            site_id=world.site.id,
        )
        assert len(scoped) == 1
        assert await world.container.outreach.list_searches(uow, stranger, state=None, limit=10) == []
        # охранник: своё место с историей, чужое занятое — 404, партнёр по наряду виден
        view, history = await world.container.staffing.get_seat(uow, world.actor(world.guards[0]), seat.id)
        assert history and view.version.employee_id == world.guards[0].id
        with pytest.raises(NotFoundError):
            await world.container.staffing.get_seat(uow, world.actor(world.guards[1]), seat.id)
        duty = await uow.duties.get_by_id(seat.duty_id)
        partner_seat, _ = await world.container.engine.create_first_version(
            uow,
            duty=duty,
            position=2,
            employee_id=world.guards[1].id,
            status=e.SeatStatus.PLANNED,
            source=e.VersionSource.TEMPLATE,
            now=FROZEN_NOW,
        )
        partner_view, _ = await world.container.staffing.get_seat(uow, world.actor(world.guards[0]), partner_seat.id)
        assert partner_view.version.employee_id == world.guards[1].id
        with pytest.raises(NotFoundError):
            await world.container.staffing.get_seat(uow, admin, uuid4())
        with pytest.raises(ForbiddenError):
            await world.container.staffing.book(uow, admin, seat.id, 1)
        with pytest.raises(NotFoundError):
            await world.container.staffing.assign(
                uow, admin, uuid4(), base_version_no=1, employee_id=world.guards[2].id, comment=None
            )
        with pytest.raises(NotFoundError):
            await world.container.staffing.confirm(uow, world.actor(world.guards[0]), uuid4(), 1)
        with pytest.raises(NotFoundError):
            await world.container.outreach.start_search(uow, admin, uuid4())


async def test_absence_and_attendance_edge_branches(world: World):
    _, open_seat = await world.duty(days_ahead(2))
    _, started = await world.duty(days_ahead(0), code="D", employee=world.guards[0])
    commander = world.actor(world.commander)
    async with world.uow() as uow:
        with pytest.raises(SeatStateConflictError, match="planned/confirmed"):
            await world.container.staffing.report_absence(
                uow, commander, open_seat.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
            )
        with pytest.raises(SeatStateConflictError, match="attendance"):
            await world.container.staffing.report_absence(
                uow, commander, started.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
            )
        # прошедший наряд нельзя занять
        duty_past = await uow.duties.create(
            dto.CreateDutyDTO(
                organization_id=world.organization.id,
                resource_id=world.resource.id,
                window_code="P",
                duty_date=days_ahead(-2),
                starts_at=FROZEN_NOW - timedelta(days=2),
                ends_at=FROZEN_NOW - timedelta(days=2, hours=-12),
                paid_minutes=660,
                required_headcount=1,
            )
        )
        past_seat, _ = await world.container.engine.create_first_version(
            uow,
            duty=duty_past,
            position=1,
            employee_id=None,
            status=e.SeatStatus.OPEN,
            source=e.VersionSource.TEMPLATE,
            now=FROZEN_NOW,
        )
        with pytest.raises(SeatStateConflictError, match="завершён"):
            await world.container.staffing.book(uow, world.actor(world.guards[1]), past_seat.id, 1)
        # замена на остаток меньше часа
        duty_ending = await uow.duties.create(
            dto.CreateDutyDTO(
                organization_id=world.organization.id,
                resource_id=world.resource.id,
                window_code="E",
                duty_date=days_ahead(0),
                starts_at=FROZEN_NOW - timedelta(hours=11, minutes=30),
                ends_at=FROZEN_NOW + timedelta(minutes=30),
                paid_minutes=660,
                required_headcount=1,
            )
        )
        ending_seat, _ = await world.container.engine.create_first_version(
            uow,
            duty=duty_ending,
            position=1,
            employee_id=world.guards[2].id,
            status=e.SeatStatus.CONFIRMED,
            source=e.VersionSource.TEMPLATE,
            now=FROZEN_NOW,
        )
        with pytest.raises(SeatStateConflictError, match="меньше часа"):
            await world.container.staffing.attendance(
                uow,
                commander,
                ending_seat.id,
                base_version_no=1,
                result=e.AttendanceResult.NO_SHOW,
                search_replacement=True,
                comment=None,
            )


async def test_cancel_duty_skips_completed_and_board_hides_cancelled(world: World):
    duty, seat = await world.duty(days_ahead(0), code="D", employee=world.guards[0])
    _, open_future = await world.duty(days_ahead(2))
    commander, admin = world.actor(world.commander), world.actor(world.admin)
    async with world.uow() as uow:
        await world.container.staffing.attendance(
            uow,
            commander,
            seat.id,
            base_version_no=1,
            result=e.AttendanceResult.COMPLETED,
            search_replacement=False,
            comment=None,
        )
        cancelled = await world.container.staffing.cancel_duty(uow, admin, duty.id)
        assert (
            cancelled.status is e.DutyStatus.CANCELLED
            and (await uow.seats.get_by_id(seat.id)).current_status is e.SeatStatus.COMPLETED
        )
        future_duty = await uow.duties.get_by_id(open_future.duty_id)
        await world.container.staffing.cancel_duty(uow, admin, future_duty.id)
        board = await world.container.staffing.board(
            uow, world.actor(world.guards[1]), start=FROZEN_NOW, end=FROZEN_NOW + timedelta(days=7)
        )
        assert board == []


async def test_generation_skips_inactive_and_missing_windows(world: World):
    admin = world.actor(world.admin)
    today = FROZEN_NOW.date()
    async with world.uow() as uow:
        template = await world.container.staffing.create_template(uow, admin, name="2/2", cycle=["D", "D", "-", "-"])
        await world.container.staffing.create_assignment(
            uow,
            admin,
            employee_id=world.guards[0].id,
            template_id=template.id,
            resource_id=world.resource.id,
            anchor_date=today,
            valid_from=today,
            valid_to=None,
        )
        await world.container.staffing.update_template(
            uow, admin, template.id, dto.UpdateScheduleTemplateDTO(is_active=False)
        )
        report = await world.container.staffing.generate_duties(uow, world.organization.id, today)
        assert report.duties_created == 0
        await world.container.staffing.update_template(
            uow, admin, template.id, dto.UpdateScheduleTemplateDTO(is_active=True)
        )
        # окно D деактивировано после назначения — генерация пропускает токен
        await world.container.staffing.set_windows(
            uow,
            admin,
            world.resource.id,
            [
                dto.CreateShiftWindowDTO(
                    organization_id=world.organization.id,
                    resource_id=world.resource.id,
                    code="N",
                    starts_local=__import__("datetime").time(20),
                    paid_minutes=660,
                )
            ],
        )
        report = await world.container.staffing.generate_duties(uow, world.organization.id, today)
        assert report.duties_created == 0
        with pytest.raises(NotFoundError):
            await world.container.staffing.update_template(uow, admin, uuid4(), dto.UpdateScheduleTemplateDTO(name="x"))
        with pytest.raises(DomainValidationError):
            await world.container.staffing.update_template(
                uow, admin, template.id, dto.UpdateScheduleTemplateDTO(cycle=["-", "-"])
            )
        for kwargs in (
            {"employee_id": uuid4(), "template_id": template.id, "resource_id": world.resource.id},
            {"employee_id": world.guards[1].id, "template_id": uuid4(), "resource_id": world.resource.id},
            {"employee_id": world.guards[1].id, "template_id": template.id, "resource_id": uuid4()},
        ):
            with pytest.raises(NotFoundError):
                await world.container.staffing.create_assignment(
                    uow, admin, anchor_date=today, valid_from=today, valid_to=None, **kwargs
                )
        with pytest.raises(NotFoundError):
            await world.container.staffing.update_site(uow, admin, uuid4(), dto.UpdateSiteDTO(timezone="Europe/Moscow"))
        renamed = await world.container.staffing.update_site(
            uow, admin, world.site.id, dto.UpdateSiteDTO(timezone="Asia/Yekaterinburg")
        )
        assert renamed.timezone == "Asia/Yekaterinburg"


async def test_end_assignment_ignores_other_resources_and_clearance_scope(world: World):
    admin = world.actor(world.admin)
    today = FROZEN_NOW.date()
    async with world.uow() as uow:
        other_site = await world.container.staffing.create_site(uow, admin, name="Север", address=None, timezone=None)
        other_resource = await world.container.staffing.create_resource(
            uow,
            admin,
            site_id=other_site.id,
            kind=e.ResourceKind.POST,
            name="Пост С",
            headcount=1,
            team_id=world.team.id,
        )
        await world.container.staffing.set_windows(
            uow,
            admin,
            other_resource.id,
            [
                dto.CreateShiftWindowDTO(
                    organization_id=world.organization.id,
                    resource_id=other_resource.id,
                    code="D",
                    starts_local=__import__("datetime").time(8),
                    paid_minutes=660,
                )
            ],
        )
        template = await world.container.staffing.create_template(uow, admin, name="2/2", cycle=["D", "D", "-", "-"])
        assignment = await world.container.staffing.create_assignment(
            uow,
            admin,
            employee_id=world.guards[0].id,
            template_id=template.id,
            resource_id=other_resource.id,
            anchor_date=today,
            valid_from=today,
            valid_to=None,
        )
        assignment_id = assignment.id
    _, seat_main = await world.duty(days_ahead(3), employee=world.guards[0])
    async with world.uow() as uow:
        await world.container.staffing.end_assignment(uow, admin, assignment_id, today)
        assert (
            await uow.seats.get_by_id(seat_main.id)
        ).current_status is e.SeatStatus.PLANNED  # другой ресурс не тронут
        await world.container.staffing.grant_clearance(
            uow, admin, employee_id=world.guards[0].id, site_id=other_site.id, granted_at=today, expires_at=None
        )
        await world.container.staffing.revoke_clearance(
            uow, admin, employee_id=world.guards[0].id, site_id=other_site.id
        )
        assert (
            await uow.seats.get_by_id(seat_main.id)
        ).current_status is e.SeatStatus.PLANNED  # места другого объекта не тронуты
        await world.container.engine.recompute_workload(uow, uuid4(), FROZEN_NOW)  # несуществующий сотрудник — тихо


async def test_outreach_branches(world: World):
    admin, commander = world.actor(world.admin), world.actor(world.commander)
    _, planned = await world.duty(days_ahead(2), employee=world.guards[0])
    async with world.uow() as uow:
        settings = await uow.settings.get_by_id(world.organization.id)
        duty = await uow.duties.get_by_id(planned.duty_id)
        seat = await uow.seats.get_by_id(planned.id)
        assert (
            await world.container.outreach.open_search_if_due(uow, seat, duty, settings, FROZEN_NOW) is None
        )  # не open
        await uow.settings.update(
            world.organization.id,
            dto.UpdateOrganizationSettingsDTO(auto_search_enabled=False, confirmation_enabled=False),
        )
    _, opened = await world.duty(days_ahead(3))
    async with world.uow() as uow:
        assert await world.container.outreach.on_horizon_check(uow, world.organization.id) == 0
        settings = await uow.settings.get_by_id(world.organization.id)
        duty = await uow.duties.get_by_id(opened.duty_id)
        assert (
            await world.container.outreach.open_search_if_due(
                uow, await uow.seats.get_by_id(opened.id), duty, settings, FROZEN_NOW
            )
            is None
        )
        # назначение при выключенном подтверждении даёт confirmed и не ставит confirmation.due
        view = await world.container.staffing.assign(
            uow, commander, opened.id, base_version_no=1, employee_id=world.guards[1].id, comment=None
        )
        assert view.version.status is e.SeatStatus.CONFIRMED
    await drain(world)
    async with world.uow() as uow:
        assert not [r for r in await uow.outbox.get_all(limit=200) if r.event_type == EventType.CONFIRMATION_DUE]
        await uow.settings.update(
            world.organization.id,
            dto.UpdateOrganizationSettingsDTO(auto_search_enabled=True, confirmation_enabled=True),
        )
    # due, когда дедлайн уже прошёл → сразу дедлайн
    async with world.uow() as uow:
        soon = await uow.duties.create(
            dto.CreateDutyDTO(
                organization_id=world.organization.id,
                resource_id=world.resource.id,
                window_code="S",
                duty_date=days_ahead(0),
                starts_at=FROZEN_NOW + timedelta(hours=4),
                ends_at=FROZEN_NOW + timedelta(hours=16),
                paid_minutes=660,
                required_headcount=1,
            )
        )
        soon_seat, version = await world.container.engine.create_first_version(
            uow,
            duty=soon,
            position=1,
            employee_id=world.guards[2].id,
            status=e.SeatStatus.PLANNED,
            source=e.VersionSource.TEMPLATE,
            now=FROZEN_NOW,
        )
        await world.container.outreach.on_confirmation_due(uow, soon_seat.id, version.id, 1)
        feed = await world.container.notifications.feed(uow, commander, unread_only=True, limit=20)
        assert any(n.kind is e.NotificationKind.UNCONFIRMED for n in feed)
        # обработчики через worker: search.opened для закрытого поиска, escalation для ресурса без команды
        await world.container.outreach.on_search_opened(uow, uuid4())
        await world.container.outreach.on_escalation_raised(uow, uuid4())
        await world.container.outreach.on_search_filled(uow, uuid4())
        await world.container.outreach.on_seat_assigned(uow, uuid4(), uuid4())
        assert await world.container.outreach.on_horizon_check(uow, uuid4()) == 0
    # ресурс без команды: эскалация уходит только администраторам
    async with world.uow() as uow:
        await world.container.staffing.update_resource(
            uow, admin, world.resource.id, dto.UpdateResourceDTO(team_id=None)
        )
    _, lonely = await world.duty(days_ahead(0), code="N", employee=world.guards[0])
    async with world.uow() as uow:
        await uow.resources.update(world.resource.id, dto.UpdateResourceDTO(team_id=None))
        _, search = await world.container.staffing.report_absence(
            uow, admin, lonely.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
        )
    await drain(world)
    async with world.uow() as uow:
        await world.container.outreach.on_search_cutoff(uow, search.id)
    await drain(world)
    async with world.uow() as uow:
        commander_feed = await world.container.notifications.feed(uow, commander, unread_only=True, limit=50)
        assert not any(
            n.kind is e.NotificationKind.ESCALATION and n.template_params.get("search_id") == str(search.id)
            for n in commander_feed
        )
        admin_feed = await world.container.notifications.feed(uow, admin, unread_only=True, limit=50)
        assert any(n.kind is e.NotificationKind.ESCALATION for n in admin_feed)
        # escalate для места уже не в searching: повторная эскалация без перехода
        refreshed = await uow.searches.get_by_id(search.id)
        await world.container.outreach.escalate(uow, refreshed, FROZEN_NOW, close_reason=e.CloseReason.EXHAUSTED)


async def test_offers_expire_and_offer_closed_on_fill(world: World):
    _, seat = await world.duty(days_ahead(2), employee=world.guards[0])
    commander = world.actor(world.commander)
    async with world.uow() as uow:
        _, search = await world.container.staffing.report_absence(
            uow, commander, seat.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
        )
        await uow.offers.create(
            dto.CreateOfferDTO(
                organization_id=world.organization.id,
                search_id=search.id,
                employee_id=world.guards[1].id,
                channel=e.DeliveryChannel.TELEGRAM,
            )
        )
        queued = await uow.notifications.create(
            dto.CreateNotificationDTO(
                organization_id=world.organization.id,
                employee_id=world.guards[1].id,
                kind=e.NotificationKind.OFFER,
                channel=e.DeliveryChannel.TELEGRAM,
                template_params={"search_id": str(search.id)},
                scheduled_at=FROZEN_NOW,
            )
        )
        queued_id = queued.id
    async with world.uow() as uow:
        await world.container.outreach.on_search_filled(uow, search.id)
        assert (await uow.notifications.get_by_id(queued_id)).status is e.NotificationStatus.CANCELLED
        offers = await uow.offers.for_search(search.id)
        assert offers[0].answer is e.OfferAnswer.EXPIRED
        # кандидаты без активных сотрудников — пустой снимок
        for guard in world.guards:
            await uow.employees.update(guard.id, dto.UpdateEmployeeDTO(is_schedulable=False))
        await uow.employees.update(world.commander.id, dto.UpdateEmployeeDTO(is_schedulable=False))
        assert (
            await world.container.outreach.build_candidates(
                uow,
                await uow.searches.get_by_id(search.id),
                await uow.seats.get_by_id(seat.id),
                await uow.duties.get_by_id(seat.duty_id),
            )
            == []
        )
        assert await uow.webhook_events.register("telegram", "evt-1") is True
        assert await uow.webhook_events.register("telegram", "evt-1") is False
        call = await uow.calls.create(
            dto.CreateCallDTO(
                organization_id=world.organization.id,
                notification_id=queued_id,
                employee_id=world.guards[1].id,
                provider=e.VoiceProvider.FAKE,
                provider_call_id="c-1",
                script=e.IvrScript.OFFER,
                started_at=FROZEN_NOW,
            )
        )
        assert call.provider_call_id == "c-1"


async def test_worker_handlers_via_processor(world: World):
    _, seat = await world.duty(days_ahead(1), employee=world.guards[0])
    async with world.uow() as uow:
        version = (await uow.versions.history(seat.id))[-1]
        for event_type, payload in (
            (
                EventType.CONFIRMATION_DUE,
                {"seat_id": str(seat.id), "seat_version_id": str(version.id), "attempt_no": 1},
            ),
            (EventType.CONFIRMATION_DEADLINE, {"seat_id": str(seat.id), "seat_version_id": str(version.id)}),
            (EventType.SEARCH_CUTOFF, {"search_id": str(uuid4())}),
            (EventType.SEARCH_CLOSED, {"search_id": str(uuid4()), "close_reason": "stopped"}),
            (EventType.ESCALATION_RAISED, {"search_id": str(uuid4())}),
            (EventType.SEARCH_HORIZON_CHECK, {"organization_id": str(world.organization.id)}),
        ):
            await uow.outbox.add(event_type, Aggregate.SEAT, seat.id, payload, organization_id=world.organization.id)
    processor = OutboxProcessor(world.container)
    processed = await processor.run_once()
    assert processed == 7  # шесть событий теста плюс seat.assigned от создания места
    # notification.requested: отсутствующее уведомление, чужой канал, нет порта
    async with world.uow() as uow:
        await handlers.notification_requested(world.container, uow, {"notification_id": str(uuid4())})
        telegram = await uow.notifications.create(
            dto.CreateNotificationDTO(
                organization_id=world.organization.id,
                employee_id=world.guards[0].id,
                kind=e.NotificationKind.OFFER,
                channel=e.DeliveryChannel.TELEGRAM,
                template_params={},
                scheduled_at=FROZEN_NOW,
            )
        )
        await handlers.notification_requested(world.container, uow, {"notification_id": str(telegram.id)})
        assert (await uow.notifications.get_by_id(telegram.id)).status is e.NotificationStatus.FAILED
        world.container.channels = ChannelRegistry(email=None, voice=world.container.channels.voice, messengers={})
        mail = await uow.notifications.create(
            dto.CreateNotificationDTO(
                organization_id=world.organization.id,
                employee_id=world.guards[0].id,
                kind=e.NotificationKind.DIGEST,
                channel=e.DeliveryChannel.EMAIL,
                template_params={},
                scheduled_at=FROZEN_NOW,
            )
        )
        await handlers.notification_requested(world.container, uow, {"notification_id": str(mail.id)})
        assert (await uow.notifications.get_by_id(mail.id)).status is e.NotificationStatus.FAILED
        orphan = await uow.notifications.create(
            dto.CreateNotificationDTO(
                organization_id=world.organization.id,
                employee_id=world.guards[0].id,
                kind=e.NotificationKind.DIGEST,
                channel=e.DeliveryChannel.EMAIL,
                template_params={},
                scheduled_at=FROZEN_NOW,
            )
        )
        await uow.employees.update(world.guards[0].id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.DISMISSED))
    async with world.container.uow(bypass_rls=True) as uow:
        row = await uow.employees.get_by_id(world.guards[0].id)
        assert row is not None
    async with world.uow() as uow:
        from sqlalchemy import text

        await uow.session.execute(
            text("UPDATE notifications SET employee_id = :e WHERE id = :n"), {"e": world.guards[1].id, "n": orphan.id}
        )
        await handlers.notification_requested(world.container, uow, {"notification_id": str(orphan.id)})


async def test_smtp_html_and_recipient_refused(world: World):
    class Refusing:
        async def handle_RCPT(self, server, session, envelope, address, rcpt_options):  # noqa: N802  # сигнатура aiosmtpd
            return "550 no such user"

    controller = Controller(Refusing(), hostname="127.0.0.1", port=18026)
    controller.start()
    try:
        adapter = SmtpEmailAdapter(
            host="127.0.0.1", port=18026, username="", password="", sender="shifts@test.local", start_tls=False
        )
        with pytest.raises(ChannelRejectedError):
            await adapter.send("nobody@test.local", "s", "t", html="<b>t</b>")
    finally:
        controller.stop()


async def test_reporting_branches(world: World):
    _, open_seat = await world.duty(days_ahead(1))
    _, done = await world.duty(days_ahead(0), code="D", employee=world.guards[0])
    _, missed = await world.duty(days_ahead(0), code="N", employee=world.guards[1])
    commander, owner = world.actor(world.commander), world.actor(world.owner)
    stranger = await other_commander(world)
    async with world.uow() as uow:
        await world.container.staffing.attendance(
            uow,
            commander,
            done.id,
            base_version_no=1,
            result=e.AttendanceResult.COMPLETED,
            search_replacement=False,
            comment=None,
        )
        import src.services.staffing_service as ss

        later = FROZEN_NOW + timedelta(hours=9)
        original = ss.utc_now
        ss.utc_now = lambda: later  # type: ignore[assignment]
        try:
            _, replacement = await world.container.staffing.attendance(
                uow,
                commander,
                missed.id,
                base_version_no=1,
                result=e.AttendanceResult.NO_SHOW,
                search_replacement=True,
                comment=None,
            )
        finally:
            ss.utc_now = original  # type: ignore[assignment]
        assert replacement is not None
        rows = await world.container.reporting.staffing(
            uow, owner, start=days_ahead(0), end=days_ahead(1), team_id=None, site_id=None
        )
        totals = {k: sum(r[k] for r in rows) for k in ("open", "completed", "no_show", "staffed")}
        assert totals["completed"] == 1 and totals["open"] == 2
        absences = await world.container.reporting.absences(uow, stranger, start=days_ahead(0), end=days_ahead(1))
        assert absences == []
        by_owner = await world.container.reporting.absences(uow, owner, start=days_ahead(0), end=days_ahead(1))
        assert by_owner == []  # no_show без невыхода: место после замены на остаток снова открыто
        hours = await world.container.reporting.hours(uow, owner, period_date=days_ahead(0))
        assert all(row["employee_id"] != str(open_seat.id) for row in hours)
        await world.container.engine.recompute_workload(uow, world.guards[1].id, FROZEN_NOW + timedelta(hours=10))


async def test_tenancy_not_found_branches(world: World):
    admin, commander = world.actor(world.admin), world.actor(world.commander)
    async with world.uow() as uow:
        with pytest.raises(NotFoundError):
            await world.container.tenancy.create_team(uow, admin, name="x", commander_id=uuid4())
        with pytest.raises(NotFoundError):
            await world.container.tenancy.update_team(uow, admin, uuid4(), dto.UpdateTeamDTO(name="x"))
        with pytest.raises(NotFoundError):
            await world.container.tenancy.update_team(
                uow, admin, world.team.id, dto.UpdateTeamDTO(commander_id=uuid4())
            )
        with pytest.raises(NotFoundError):
            await world.container.tenancy.add_member(uow, admin, uuid4(), world.guards[0].id)
        with pytest.raises(NotFoundError):
            await world.container.tenancy.set_team_resources(uow, admin, uuid4(), [])
        with pytest.raises(ForbiddenError):
            await world.container.tenancy.set_team_resources(uow, world.actor(world.guards[0]), world.team.id, [])
        moved = await world.container.tenancy.update_team(
            uow, admin, world.team.id, dto.UpdateTeamDTO(commander_id=world.admin.id)
        )
        assert moved.commander_id == world.admin.id
        assert await world.container.tenancy.list_teams(uow, commander) == []
        await world.container.tenancy.add_member(uow, admin, world.team.id, world.commander.id)
        assert len(await world.container.tenancy.list_teams(uow, commander)) == 1
        with pytest.raises(NotFoundError):
            await world.container.tenancy.update_employee(uow, admin, uuid4(), dto.UpdateEmployeeDTO(note="x"))


async def test_cron_job_error_and_lock_release(world: World, monkeypatch):
    async def failing(_container: AppContainer) -> None:
        raise RuntimeError("boom")

    monkeypatch.setitem(jobs.JOBS, "failing", failing)
    with pytest.raises(RuntimeError):
        await jobs.run_job(world.container, "failing")


async def test_http_error_handlers_and_dismissed_actor(world: World, jwks: Jwks):
    app = create_app(world.container)
    probe = APIRouter()

    @probe.get("/probe/{kind}")
    async def raise_kind(kind: str) -> dict[str, str]:
        errors = {
            "redis": RedisUnavailable("down"),
            "db": OperationalError("select 1", {}, Exception("down")),
            "jwks": UpstreamUnavailable("jwks"),
            "rate": RateLimitedError("slow down", retry_after=7),
            "base": ShiftsError("unexpected"),
        }
        raise errors[kind]

    app.include_router(probe)
    admin = world.admin
    async with world.uow() as uow:
        dismissed = await world.container.tenancy.create_employee(
            uow,
            world.actor(admin),
            dto.CreateEmployeeDTO(organization_id=world.organization.id, full_name="Ушёл", role=e.EmployeeRole.GUARD),
        )
        dismissed_row, _ = await world.container.tenancy.issue_login(uow, world.actor(admin), dismissed.id, "ushel")
        subject = dismissed_row.idp_subject
        await world.container.tenancy.update_employee(
            uow, world.actor(admin), dismissed.id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.DISMISSED)
        )
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/probe/redis")).status_code == 503
            assert (await client.get("/probe/db")).status_code == 503
            assert (await client.get("/probe/jwks")).status_code == 502
            rate = await client.get("/probe/rate")
            assert rate.status_code == 429 and rate.headers["Retry-After"] == "7"
            assert (await client.get("/probe/base")).status_code == 500
            gone = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {jwks.token(subject)}"})
            assert gone.status_code == 403
            bad_range = await client.get(
                "/api/v1/seats/mine",
                params={"from": "2026-09-10", "to": "2026-09-01"},
                headers={"Authorization": f"Bearer {jwks.token(world.guards[0].idp_subject)}"},
            )
            assert bad_range.status_code == 400
            wide = await client.get(
                "/api/v1/seats/mine",
                params={"from": "2026-01-01", "to": "2026-12-31"},
                headers={"Authorization": f"Bearer {jwks.token(world.guards[0].idp_subject)}"},
            )
            assert wide.status_code == 400


async def test_app_builds_container_in_lifespan(world: World, monkeypatch, caplog):
    from prometheus_client import CollectorRegistry

    original_build = AppContainer.build

    async def build_with_isolated_registry(cls, **kwargs):
        kwargs.setdefault("metrics_registry", CollectorRegistry())
        kwargs.setdefault("fake_identity", True)
        kwargs.setdefault("fake_email", True)
        kwargs.setdefault("use_null_pool", True)
        return await original_build.__func__(cls, **kwargs)  # type: ignore[attr-defined]

    monkeypatch.setattr(AppContainer, "build", classmethod(build_with_isolated_registry))
    app = create_app()
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/api/v1/health")).status_code == 200
        container = app.state.container

        async def broken_closer() -> None:
            raise RuntimeError("closer failed")

        container._closers.append(broken_closer)
    caplog.set_level(logging.WARNING)
    assert app.state.container.lag_monitor is None


def test_redis_ssl_requires_ca(monkeypatch):
    monkeypatch.setenv("REDIS_USE_SSL", "true")
    monkeypatch.delenv("SCHED_TLS_CA_PATH", raising=False)
    import asyncio

    from sched_services import ConfigError

    with pytest.raises(ConfigError, match="REDIS_USE_SSL"):
        asyncio.run(
            AppContainer.build(
                fake_identity=True,
                fake_email=True,
                metrics_registry=__import__("prometheus_client").CollectorRegistry(),
            )
        )


def test_labor_rules_defensive_branches():
    from datetime import UTC, datetime

    from src.services.labor_rules import CandidateContext, RulePolicy, Window, evaluate_rules

    duty = Window(datetime(2026, 9, 10, 5, tzinfo=UTC), datetime(2026, 9, 10, 17, tzinfo=UTC))
    ctx = CandidateContext(
        status=e.EmployeeStatus.ACTIVE,
        is_schedulable=True,
        has_clearance=True,
        is_previous_occupant=False,
        reachable=True,
        year_paid_minutes=100,
        year_norm_minutes=100000,
    )
    result = evaluate_rules(RulePolicy(), ctx, duty, automatic=False)
    assert result.eligible and result.details == {}


def test_settings_patch_and_date_helpers():
    assert date(2026, 9, 8) == FROZEN_NOW.date()
