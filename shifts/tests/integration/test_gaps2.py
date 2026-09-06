"""Остаточные ветки: остаток смены и оплата, дедлайн подтверждения, немедленная эскалация, scope командира, цикл воркера."""

import asyncio
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from asgi_lifespan import LifespanManager

from src.api.routers import duties as duties_router, seats as seats_router
from src.app import create_app
from src.db import dto, enums as e
from src.exceptions import (
    ChannelUnavailableError,
    ForbiddenError,
    NotFoundError,
    SeatStateConflictError,
    ServiceUnavailableError,
)
from src.schemas import seats as seat_schemas
from src.services import tenancy_service, views
from src.services.events import EventType
from src.worker import handlers
from src.worker.processor import OutboxProcessor
from tests.conftest import FROZEN_NOW, World, days_ahead

pytestmark = pytest.mark.integration


def factory(world: World, actor):  # фабрика UoW как в DI
    return lambda: world.container.uow(actor.organization_id)


async def test_book_unknown_seat_and_stale_base_version(world: World):
    guard = world.actor(world.guards[0])
    _, seat = await world.duty(days_ahead(2), employee=world.guards[0])
    async with world.uow() as uow:
        with pytest.raises(NotFoundError):
            await world.container.staffing.book(uow, guard, uuid4(), base_version_no=1)
    async with world.uow() as uow:
        with pytest.raises(SeatStateConflictError):
            await world.container.staffing.confirm(uow, guard, seat.id, base_version_no=7)


async def test_confirmation_unreachable_then_deadline_no_answer(world: World):
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        silent = await world.container.tenancy.create_employee(
            uow,
            admin,
            dto.CreateEmployeeDTO(
                organization_id=world.organization.id, full_name="Без логина", role=e.EmployeeRole.GUARD
            ),
        )
    _, silent_seat = await world.duty(days_ahead(2), code="N", employee=silent)
    async with world.uow() as uow:
        await world.container.outreach.on_confirmation_due(uow, silent_seat.id, silent_seat.current_version_id, 1)
        assert await uow.notifications.feed(silent.id, unread_only=False, limit=10) == []

    _, seat = await world.duty(days_ahead(2), employee=world.guards[0])
    async with world.uow() as uow:
        await world.container.outreach.on_confirmation_due(uow, seat.id, seat.current_version_id, 1)
    async with world.uow() as uow:
        await world.container.outreach.on_confirmation_deadline(uow, seat.id, seat.current_version_id)
        confirmations = await uow.confirmations.open_for_version(seat.current_version_id)
        assert confirmations == []
        answered = [c for c in await uow.confirmations.get_all() if c.seat_version_id == seat.current_version_id]
        assert [c.answer for c in answered] == [e.ConfirmationAnswer.NO_ANSWER]
        commander_feed = await uow.notifications.feed(world.commander.id, unread_only=False, limit=10)
        assert e.NotificationKind.UNCONFIRMED in {n.kind for n in commander_feed}


async def test_search_opened_after_cutoff_stays_active_and_warns_commander(world: World):
    """ADR 0020: срок уже наступил — поиск идёт до начала смены, командир получает уведомление сразу."""
    admin, commander = world.actor(world.admin), world.actor(world.commander)
    async with world.uow() as uow:
        await world.container.tenancy.update_settings(
            uow,
            admin,
            dto.UpdateOrganizationSettingsDTO(
                urgent_lead_hours=60, escalate_before_hours=48, updated_by=admin.employee_id
            ),
        )
    duty, seat = await world.duty(days_ahead(1))
    started = await seats_router.start_search(seat.id, commander, factory(world, commander), world.container)
    assert started.cutoff_at == duty.starts_at and started.urgent is True
    async with world.uow() as uow:
        await world.container.outreach.on_search_opened(uow, started.search_id)
        await world.container.outreach.on_escalation_raised(uow, started.search_id)
    async with world.uow() as uow:
        search = await uow.searches.get_by_id(started.search_id)
        assert search is not None and search.state is e.SearchState.ACTIVE
        refreshed = await uow.seats.get_by_id(seat.id)
        assert refreshed is not None and refreshed.current_status is e.SeatStatus.SEARCHING
        feed = await world.container.notifications.feed(uow, commander, unread_only=True, limit=10)
        warned = [n for n in feed if n.kind is e.NotificationKind.ESCALATION]
        assert warned and warned[0].template_params["search_active"] == "yes"
        stopped = await world.container.outreach.stop_search(uow, commander, started.search_id)
        assert stopped.state is e.SearchState.CANCELLED


async def test_commander_without_resources_sees_nothing(world: World):
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        lonely = await world.container.tenancy.create_employee(
            uow,
            admin,
            dto.CreateEmployeeDTO(
                organization_id=world.organization.id, full_name="Командир Б", role=e.EmployeeRole.COMMANDER
            ),
        )
        await world.container.tenancy.create_team(uow, admin, name="Команда Б", commander_id=lonely.id)
    lonely_actor = world.actor(lonely)
    _, seat = await world.duty(days_ahead(2))
    await seats_router.start_search(
        seat.id, world.actor(world.commander), factory(world, world.actor(world.commander)), world.container
    )
    _, absent = await world.duty(days_ahead(3), employee=world.guards[1])
    await seats_router.absence(
        absent.id,
        seat_schemas.AbsenceRequest(base_version_no=1, reason_code=e.ReasonCode.SICK),
        world.actor(world.commander),
        factory(world, world.actor(world.commander)),
        world.container,
    )
    frm, to = days_ahead(0), days_ahead(5)
    async with world.uow() as uow:
        assert await world.container.outreach.list_searches(uow, lonely_actor, state=None, limit=50) == []
        assert await world.container.reporting.absences(uow, lonely_actor, start=frm, end=to) == []
    assert await duties_router.list_duties(admin, factory(world, admin), world.container, frm, to, None, None)


async def test_no_show_remainder_paid_proportionally_and_reported(world: World):
    admin, commander, owner = world.actor(world.admin), world.actor(world.commander), world.actor(world.owner)
    _, today = await world.duty(days_ahead(0), employee=world.guards[0])  # D 08:00 МСК уже идёт в FROZEN_NOW
    plain = await seats_router.attendance(
        today.id,
        seat_schemas.AttendanceRequest(base_version_no=1, result=e.AttendanceResult.NO_SHOW, search_replacement=False),
        commander,
        factory(world, commander),
        world.container,
    )
    assert plain.replacement is None and plain.seat.version.status is e.SeatStatus.NO_SHOW

    async with world.uow() as uow:  # второй пост без команды: кандидаты без «своих»
        post2 = await world.container.staffing.create_resource(
            uow, admin, site_id=world.site.id, kind=e.ResourceKind.POST, name="Пост 2", headcount=1, team_id=None
        )
        await world.container.staffing.set_windows(
            uow,
            admin,
            post2.id,
            [
                dto.CreateShiftWindowDTO(
                    organization_id=world.organization.id,
                    resource_id=post2.id,
                    code="D",
                    starts_local=world.windows["D"].starts_local,
                    duration_minutes=world.windows["D"].duration_minutes,
                    paid_minutes=world.windows["D"].paid_minutes,
                )
            ],
        )
    _, running = await world.duty(days_ahead(0), employee=world.guards[1], resource=post2)
    result = await seats_router.attendance(
        running.id,
        seat_schemas.AttendanceRequest(base_version_no=1, result=e.AttendanceResult.NO_SHOW, search_replacement=True),
        admin,  # пост без команды — вне области командира, отмечает администратор
        factory(world, admin),
        world.container,
    )
    assert result.replacement is not None and result.replacement.version.status is e.SeatStatus.SEARCHING
    async with world.uow() as uow:
        search = await uow.searches.active_for_seat(running.id)
        assert search is not None
        await world.container.outreach.on_search_opened(uow, search.id)  # смена идёт: поиск до её конца (ADR 0020)
        assert all(not c.in_team for c in await uow.candidates.for_search(search.id))
        searching = await uow.seats.get_by_id(running.id)
        assert searching is not None and searching.current_status is e.SeatStatus.SEARCHING
        assert search.cutoff_at > FROZEN_NOW
        current = await uow.versions.get_by_id(searching.current_version_id)
        assert current is not None
    assigned = await seats_router.assign(
        running.id,
        seat_schemas.AssignRequest(base_version_no=current.version_no, employee_id=world.guards[2].id),
        admin,
        factory(world, admin),
        world.container,
    )
    assert assigned.version.employee_id == world.guards[2].id
    frm, to = days_ahead(0), days_ahead(2)
    async with world.uow() as uow:
        remainder = await uow.seats.get_by_id(running.id)
        assert remainder is not None
        version = await uow.versions.get_by_id(remainder.current_version_id)
        assert version is not None and version.effective_from == FROZEN_NOW  # унаследовано от версии-остатка
        duty = await uow.duties.get_by_id(remainder.duty_id)
        assert duty is not None
        minutes, extra = await uow.versions.paid_minutes_for(
            world.guards[2].id, FROZEN_NOW - timedelta(days=1), FROZEN_NOW + timedelta(days=1)
        )
        assert 0 < minutes < duty.paid_minutes
        assert extra == 1
        staffing = await world.container.reporting.staffing(uow, owner, start=frm, end=to, site_id=None, team_id=None)
        assert sum(row["no_show"] for row in staffing) == 1
        absences = await world.container.reporting.absences(uow, owner, start=frm, end=to)
        assert [row["no_show"] for row in absences if row["employee_id"] == str(world.guards[0].id)] == [1]
        hours = await world.container.reporting.hours(uow, owner, period_date=days_ahead(0))
        by_employee = {row["employee_id"]: row for row in hours}
        assert str(world.guards[2].id) in by_employee


async def test_transient_channel_failure_raises_after_bookkeeping(world: World, monkeypatch: pytest.MonkeyPatch):
    guard = world.actor(world.guards[0])
    async with world.uow() as uow:
        await world.container.tenancy.set_email(uow, guard, "g0@test.local")
        employee = await uow.employees.get_by_id(world.guards[0].id)
        assert employee is not None
        created = await world.container.notifications.notify(
            uow, kind=e.NotificationKind.DIGEST, employee=employee, params={"digest_date": "2026-09-08"}, now=FROZEN_NOW
        )
    email_notification = next(n for n in created if n.channel is e.DeliveryChannel.EMAIL)

    async def broken_send(*args, **kwargs):
        raise ChannelUnavailableError("smtp down")

    email_port = world.container.channels.email
    assert email_port is not None
    monkeypatch.setattr(email_port, "send", broken_send)
    with pytest.raises(ChannelUnavailableError):
        async with world.uow() as uow:
            await handlers.notification_requested(world.container, uow, {"notification_id": str(email_notification.id)})
    async with world.uow() as uow:
        refreshed = await uow.notifications.get_by_id(email_notification.id)
        assert refreshed is not None and refreshed.attempts == 1 and refreshed.status is e.NotificationStatus.QUEUED


async def test_worker_loop_skips_sleep_when_busy(world: World, monkeypatch: pytest.MonkeyPatch):
    processor = OutboxProcessor(world.container)
    stop = asyncio.Event()
    calls: list[int] = []

    async def fake_run_once() -> int:
        calls.append(1)
        if len(calls) == 2:
            stop.set()
            return 0
        return 1

    monkeypatch.setattr(processor, "run_once", fake_run_once)
    await processor.run(stop)
    assert len(calls) == 2


async def test_start_monitors_idempotent_and_empty_views(world: World):
    world.container.start_monitors()
    monitor = world.container.lag_monitor
    world.container.start_monitors()
    assert world.container.lag_monitor is monitor
    async with world.uow() as uow:
        assert await views.duty_views(uow, []) == {}


async def test_service_unavailable_carries_retry_after_and_no_lifespan_request(world: World):
    app = create_app(world.container)

    @app.get("/api/v1/_unavailable")
    async def _unavailable() -> None:
        raise ServiceUnavailableError("redis down")

    async with (
        LifespanManager(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client,
    ):
        response = await client.get("/api/v1/_unavailable")
    assert response.status_code == 503 and response.headers["Retry-After"] == "5"
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

    bare = create_app(world.container)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=bare), base_url="http://t") as client:
        response = await client.get("/api/v1/health")
    assert response.headers.get("X-Request-Id")


async def test_employee_status_transitions_and_identity_sync(world: World):
    admin = world.actor(world.admin)
    guard = world.guards[2]
    processor = OutboxProcessor(world.container)
    async with world.uow() as uow:
        same = await world.container.tenancy.update_employee(
            uow, admin, guard.id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.ACTIVE)
        )
        assert same.status is e.EmployeeStatus.ACTIVE
        await world.container.tenancy.update_employee(
            uow, admin, guard.id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.ON_LEAVE)
        )
    await processor.run_once()
    async with world.uow() as uow:
        await world.container.tenancy.update_employee(
            uow, admin, guard.id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.SUSPENDED)
        )
    await processor.run_once()
    async with world.uow() as uow:
        back = await world.container.tenancy.update_employee(
            uow, admin, guard.id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.ACTIVE)
        )
        assert back.status is e.EmployeeStatus.ACTIVE
    await processor.run_once()
    identity = world.container.identity
    assert identity.enabled[guard.idp_subject] is True  # type: ignore[attr-defined, index]  # FakeIdentityAdmin


async def test_template_assignment_schedules_confirmation_without_notice(world: World):
    _, seat = await world.duty(days_ahead(2), employee=world.guards[0])  # source = template
    async with world.uow() as uow:
        await world.container.outreach.on_seat_assigned(uow, seat.id, seat.current_version_id)
        feed = await uow.notifications.feed(world.guards[0].id, unread_only=False, limit=10)
        assert e.NotificationKind.SEAT_ASSIGNED not in {
            n.kind for n in feed
        }  # плановая смена из графика — без уведомления


async def test_notify_roles_skips_inactive_commander(world: World):
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        sleepy = await world.container.tenancy.create_employee(
            uow,
            admin,
            dto.CreateEmployeeDTO(
                organization_id=world.organization.id, full_name="Командир В", role=e.EmployeeRole.COMMANDER
            ),
        )
        await world.container.tenancy.update_employee(
            uow, admin, sleepy.id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.SUSPENDED)
        )
        created = await world.container.notifications.notify_roles(
            uow,
            kind=e.NotificationKind.UNCONFIRMED,
            organization_id=world.organization.id,
            params={"site_name": "Заря"},
            commander_id=sleepy.id,
            roles=(),
            now=FROZEN_NOW,
        )
        assert created == []


async def test_link_code_collisions(world: World, monkeypatch: pytest.MonkeyPatch):
    g0, g1, g2 = (world.actor(g) for g in world.guards)
    async with world.uow() as uow:
        taken = (await world.container.tenancy.issue_link_code(uow, g0, e.ChannelKind.TELEGRAM)).code
    codes = iter([taken, "000001"])
    monkeypatch.setattr(tenancy_service, "new_link_code", lambda: next(codes))
    async with world.uow() as uow:
        fresh = await world.container.tenancy.issue_link_code(uow, g1, e.ChannelKind.TELEGRAM)
        assert fresh.code == "000001"
    monkeypatch.setattr(tenancy_service, "new_link_code", lambda: taken)
    async with world.uow() as uow:
        with pytest.raises(ServiceUnavailableError):
            await world.container.tenancy.issue_link_code(uow, g2, e.ChannelKind.TELEGRAM)
    _ = EventType.NOTIFICATION_REQUESTED


async def test_provisioning_needs_dedicated_keycloak_client(world: World):
    from prometheus_client import CollectorRegistry
    from pydantic import SecretStr

    from src.composition import AppContainer
    from src.config import Settings

    bare = await AppContainer.build(
        fake_identity=False,
        fake_email=True,
        use_null_pool=True,
        metrics_registry=CollectorRegistry(),
        settings=Settings(keycloak_provisioning_client_secret=None),  # окружение стенда может нести секрет
    )
    try:
        async with bare.uow(bypass_rls=True) as uow:
            with pytest.raises(ServiceUnavailableError, match="KEYCLOAK_PROVISIONING_CLIENT_SECRET"):
                await bare.tenancy.provision_organization(
                    uow, slug="nokc", name="Без клиента", timezone="Europe/Moscow"
                )
            with pytest.raises(ServiceUnavailableError):
                await bare.tenancy.sync_organization_members(uow, world.organization)
        async with world.uow() as uow:  # организация без keycloak_org_id — синхронизировать нечего
            await uow.organizations.update(world.organization.id, dto.UpdateOrganizationDTO(keycloak_org_id=None))
            detached = await uow.organizations.get_by_id(world.organization.id)
            assert detached is not None
            assert await world.container.tenancy.sync_organization_members(uow, detached) == 0
    finally:
        await bare.aclose()
    configured = await AppContainer.build(
        fake_identity=False,
        fake_email=True,
        use_null_pool=True,
        metrics_registry=CollectorRegistry(),
        settings=Settings(keycloak_provisioning_client_secret=SecretStr("s")),
    )
    try:
        assert configured.identity is not None  # оба клиента собраны без обращений к Keycloak
    finally:
        await configured.aclose()
    assert world.organization is not None


async def test_board_marks_replacements_apart_from_schedule_gaps(world: World):
    guard0, guard1 = world.actor(world.guards[0]), world.actor(world.guards[1])
    _, gap = await world.duty(days_ahead(3))  # никем не занималось: дыра графика
    _, planned = await world.duty(days_ahead(4), employee=world.guards[0])
    async with world.uow() as uow:
        await world.container.staffing.decline(
            uow, guard0, planned.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
        )
    async with world.uow() as uow:
        board = {
            v.seat_id: v
            for v in await world.container.staffing.board(
                uow, guard1, start=FROZEN_NOW, end=FROZEN_NOW + timedelta(days=7)
            )
        }
    assert board[gap.id].replacement is False
    assert board[planned.id].replacement is True
    async with world.uow() as uow:  # занятое место не «внеплановое», даже с историей
        view, _ = await world.container.staffing.get_seat(uow, guard0, planned.id)
        assert view.replacement is True
        await world.container.staffing.book(
            uow, guard1, planned.id, base_version_no=board[planned.id].version.version_no
        )
        view, _ = await world.container.staffing.get_seat(uow, guard1, planned.id)
        assert view.replacement is False


async def test_subordinates_and_employee_schedule_scope(world: World):
    from src.api.routers import employees as employees_router, me as me_router

    admin, commander = world.actor(world.admin), world.actor(world.commander)
    guard0, guard1 = world.actor(world.guards[0]), world.actor(world.guards[1])
    async with (
        world.uow() as uow
    ):  # охранники мира уже в «Команде А»; заводим командира без состава и охранника вне команд
        outsider = await world.container.tenancy.create_employee(
            uow,
            admin,
            dto.CreateEmployeeDTO(
                organization_id=world.organization.id, full_name="Командир Г", role=e.EmployeeRole.COMMANDER
            ),
        )
        await world.container.tenancy.create_team(uow, admin, name="Команда Г", commander_id=outsider.id)
        loner = await world.container.tenancy.create_employee(
            uow,
            admin,
            dto.CreateEmployeeDTO(
                organization_id=world.organization.id, full_name="Без команды", role=e.EmployeeRole.GUARD
            ),
        )
    _, seat = await world.duty(days_ahead(2), employee=world.guards[0])
    frm, to = days_ahead(0), days_ahead(5)

    async with world.uow() as uow:  # командир в составе своей команды — не свой подчинённый
        await world.container.tenancy.add_member(uow, admin, world.team.id, world.commander.id)
    rows = await me_router.subordinates(commander, factory(world, commander), world.container)
    assert {r.full_name for r in rows} >= {"Охранник 1", "Охранник 2"} and rows[0].team_name == "Команда А"
    assert world.commander.id not in {r.employee_id for r in rows}
    everyone = await me_router.subordinates(admin, factory(world, admin), world.container)
    assert {r.employee_id for r in everyone} >= {world.guards[0].id}
    with pytest.raises(ForbiddenError):
        await me_router.subordinates(guard0, factory(world, guard0), world.container)

    seats = await employees_router.employee_seats(
        world.guards[0].id, commander, factory(world, commander), world.container, frm, to
    )
    assert [s.seat_id for s in seats] == [seat.id]
    by_admin = await employees_router.employee_seats(
        world.guards[0].id, admin, factory(world, admin), world.container, frm, to
    )
    assert by_admin[0].seat_id == seat.id
    own = await employees_router.employee_seats(
        world.guards[0].id, guard0, factory(world, guard0), world.container, frm, to
    )
    assert len(own) == 1
    with pytest.raises(ForbiddenError, match="другого сотрудника"):
        await employees_router.employee_seats(
            world.guards[0].id, guard1, factory(world, guard1), world.container, frm, to
        )
    outsider_actor = world.actor(outsider)
    with pytest.raises(ForbiddenError, match="вне области"):
        await employees_router.employee_seats(
            world.guards[0].id, outsider_actor, factory(world, outsider_actor), world.container, frm, to
        )
    with pytest.raises(ForbiddenError, match="вне области"):
        await employees_router.employee_seats(loner.id, commander, factory(world, commander), world.container, frm, to)
    with pytest.raises(NotFoundError):
        await employees_router.employee_seats(uuid4(), admin, factory(world, admin), world.container, frm, to)
