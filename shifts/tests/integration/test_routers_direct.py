"""Прямой await хендлеров: return после await внутри async with не трейсится через ASGITransport (см. testing.md)."""

from datetime import date

import pytest

from sched_services.jwt import TokenClaims
from src.api import dependencies as deps
from src.api.routers import duties, employees, me, reports, schedule, searches, seats, settings, sites, teams
from src.db import dto, enums as e
from src.exceptions import ForbiddenError
from src.schemas import seats as seat_schemas, staffing as staffing_schemas, tenancy as tenancy_schemas
from tests.conftest import FROZEN_NOW, World, days_ahead

pytestmark = pytest.mark.integration


def claims_for(subject: str) -> TokenClaims:
    return TokenClaims(sub=subject, iss="i", aud="a", exp=1, iat=1)


async def test_get_actor_direct(world: World):
    actor = await deps.get_actor(claims_for(world.guards[0].idp_subject or ""), world.container)
    assert actor.employee_id == world.guards[0].id
    with pytest.raises(ForbiddenError):
        await deps.get_actor(claims_for("nobody"), world.container)
    async with world.container.uow(world.organization.id) as uow:
        await uow.employees.update(world.guards[1].id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.SUSPENDED))
    with pytest.raises(ForbiddenError, match="приостановлен"):
        await deps.get_actor(claims_for(world.guards[1].idp_subject or ""), world.container)
    factory = deps.get_uow_factory(world.container, actor)
    async with factory() as uow:
        assert uow.organization_id == world.organization.id


async def test_router_handlers_direct(world: World):
    container = world.container
    admin, commander, guard = world.actor(world.admin), world.actor(world.commander), world.actor(world.guards[0])
    owner = world.actor(world.owner)
    factory = lambda actor: lambda: container.uow(actor.organization_id)  # noqa: E731  # фабрика как в DI
    _, seat = await world.duty(days_ahead(2), employee=world.guards[0])
    _, open_seat = await world.duty(days_ahead(3))
    frm, to = days_ahead(0), days_ahead(4)

    profile = await me.me(guard, factory(guard))
    assert profile.role is e.EmployeeRole.GUARD and profile.organization_timezone == "Europe/Moscow"
    assert isinstance(await me.notifications(guard, factory(guard), container, False, 10), list)
    code = await me.link_code(
        tenancy_schemas.LinkCodeRequest(kind=e.ChannelKind.TELEGRAM), guard, factory(guard), container
    )
    assert len(code.code) == 6
    channel = await me.set_email(
        tenancy_schemas.EmailChannelRequest(address="g@test.local"), guard, factory(guard), container
    )
    assert channel.kind is e.ChannelKind.EMAIL
    assert (await me.delete_channel(e.ChannelKind.EMAIL, guard, factory(guard), container)).ok

    created = await employees.create_employee(
        tenancy_schemas.EmployeeCreate(full_name="Новый", role=e.EmployeeRole.GUARD), admin, factory(admin), container
    )
    page = await employees.list_employees(admin, factory(admin), container, None, None, None, 2)
    assert len(page.items) == 2 and page.next_cursor is not None
    assert (await employees.get_employee(created.employee_id, admin, factory(admin), container)).full_name == "Новый"
    patched = await employees.patch_employee(
        created.employee_id, tenancy_schemas.EmployeePatch(note="x"), admin, factory(admin), container
    )
    assert patched.note == "x"
    issued = await employees.issue_login(
        created.employee_id, tenancy_schemas.LoginIssueRequest(login="novyi"), admin, factory(admin), container
    )
    assert issued.username == "zarya.novyi"
    assert (await employees.reset_password(created.employee_id, admin, factory(admin), container)).password
    chosen = await employees.reset_password(
        created.employee_id,
        admin,
        factory(admin),
        container,
        tenancy_schemas.PasswordResetRequest(password="Ohrana2026"),
    )
    assert chosen.password == "Ohrana2026"
    async with container.uow(world.organization.id) as uow:
        subject = (await uow.employees.get_by_id(created.employee_id)).idp_subject  # type: ignore[union-attr]  # создан выше
    assert container.identity.passwords[subject] == "Ohrana2026"  # type: ignore[attr-defined]  # FakeIdentityAdmin
    clearance = await employees.grant_clearance(
        created.employee_id,
        world.site.id,
        staffing_schemas.ClearanceCreate(granted_at=date(2026, 9, 1)),
        admin,
        factory(admin),
        container,
    )
    assert clearance.site_id == world.site.id
    assert len(await employees.list_clearances(created.employee_id, admin, factory(admin), container)) == 1
    assert (await employees.revoke_clearance(created.employee_id, world.site.id, admin, factory(admin), container)).ok

    team = await teams.create_team(
        tenancy_schemas.TeamCreate(name="Команда Б", commander_id=world.commander.id), admin, factory(admin), container
    )
    assert len(await teams.list_teams(admin, factory(admin), container)) == 2
    assert (
        await teams.patch_team(
            team.team_id, tenancy_schemas.TeamPatch(name="Команда В"), admin, factory(admin), container
        )
    ).name == "Команда В"
    member = await teams.add_member(team.team_id, created.employee_id, admin, factory(admin), container)
    assert member.employee_id == created.employee_id
    assert len(await teams.members(team.team_id, admin, factory(admin), container)) == 1
    assert (await teams.remove_member(team.team_id, created.employee_id, admin, factory(admin), container)).ok
    assert (
        await teams.set_resources(
            team.team_id, tenancy_schemas.TeamResourcesRequest(resource_ids=[]), admin, factory(admin), container
        )
    ) == []

    site = await sites.create_site(staffing_schemas.SiteCreate(name="Север"), admin, factory(admin), container)
    assert len(await sites.list_sites(admin, factory(admin), container)) == 2
    assert (
        await sites.patch_site(
            site.site_id, staffing_schemas.SitePatch(address="ул. 1"), admin, factory(admin), container
        )
    ).address == "ул. 1"
    resource = await sites.create_resource(
        staffing_schemas.ResourceCreate(site_id=site.site_id, kind=e.ResourceKind.VEHICLE, name="ГБР", headcount=2),
        admin,
        factory(admin),
        container,
    )
    assert (
        await sites.patch_resource(
            resource.resource_id, staffing_schemas.ResourcePatch(name="ГБР-1"), admin, factory(admin), container
        )
    ).name == "ГБР-1"
    assert len(await sites.list_resources(admin, factory(admin), container, site.site_id)) == 1
    windows = await sites.put_windows(
        resource.resource_id,
        staffing_schemas.WindowsPut(
            windows=[
                staffing_schemas.WindowIn(
                    code="S24", starts_local=__import__("datetime").time(8), duration_minutes=1440, paid_minutes=1320
                )
            ]
        ),
        admin,
        factory(admin),
        container,
    )
    assert windows[0].code == "S24" and len(await sites.list_windows(resource.resource_id, admin, factory(admin))) == 1

    template = await schedule.create_template(
        staffing_schemas.TemplateCreate(name="1/3", cycle=["S24", "-", "-", "-"]), admin, factory(admin), container
    )
    assert (
        await schedule.patch_template(
            template.template_id, staffing_schemas.TemplatePatch(name="сутки"), admin, factory(admin), container
        )
    ).name == "сутки"
    assert len(await schedule.list_templates(admin, factory(admin), container)) == 1
    assignment = await schedule.create_assignment(
        staffing_schemas.AssignmentCreate(
            employee_id=world.guards[1].id,
            template_id=template.template_id,
            resource_id=resource.resource_id,
            anchor_date=frm,
            valid_from=frm,
        ),
        admin,
        factory(admin),
        container,
    )
    catalog = await schedule.list_windows(admin, factory(admin), container)
    assert {w.code for w in catalog} >= {"S24"} and all(w.site_name for w in catalog)
    edited = days_ahead(6)  # день за пределами списка нарядов ниже: правка не должна менять его состав
    applied = await schedule.set_exception(
        assignment.assignment_id,
        edited,
        staffing_schemas.ExceptionPut(window_code="S24", comment="выход по просьбе"),
        admin,
        factory(admin),
        container,
    )
    assert applied.day == edited and applied.window_code == "S24"
    plan = await schedule.assignment_plan(assignment.assignment_id, admin, factory(admin), container, frm, edited)
    assert plan[-1].day == edited and plan[-1].source == "exception" and plan[-1].comment == "выход по просьбе"
    dropped = await schedule.drop_exception(assignment.assignment_id, edited, admin, factory(admin), container)
    assert dropped.day == edited

    ended = await schedule.end_assignment(
        assignment.assignment_id, staffing_schemas.AssignmentPatch(valid_to=to), admin, factory(admin), container
    )
    assert ended.valid_to == to and len(await schedule.list_assignments(admin, factory(admin), container)) == 1

    listed = await duties.list_duties(commander, factory(commander), container, frm, to, None, None)
    assert len(listed) == 2
    mine = await seats.mine(guard, factory(guard), container, frm, to)
    assert len(mine) == 1 and mine[0].duty.timezone == "Europe/Moscow"
    board = await seats.board(guard, factory(guard), container, frm, to)
    assert [s.seat_id for s in board] == [open_seat.id]
    detail = await seats.get_seat(seat.id, commander, factory(commander), container)
    assert detail.history
    own = await seats.get_seat(seat.id, guard, factory(guard), container)
    assert own.history  # своё место: история видна
    assert len(await seats.versions(seat.id, commander, factory(commander), container)) == 1
    confirmed = await seats.confirm(
        seat.id, seat_schemas.ConfirmRequest(base_version_no=1), guard, factory(guard), container
    )
    assert confirmed.version.status is e.SeatStatus.CONFIRMED
    declined = await seats.decline(
        seat.id,
        seat_schemas.AbsenceRequest(base_version_no=2, reason_code=e.ReasonCode.SICK),
        guard,
        factory(guard),
        container,
    )
    assert declined.search is not None
    booked = await seats.book(
        open_seat.id,
        seat_schemas.BookRequest(base_version_no=1),
        world.actor(world.guards[1]),
        factory(world.actor(world.guards[1])),
        container,
    )
    assert booked.version.status is e.SeatStatus.PLANNED
    absence = await seats.absence(
        open_seat.id,
        seat_schemas.AbsenceRequest(base_version_no=2, reason_code=e.ReasonCode.FAMILY),
        commander,
        factory(commander),
        container,
    )
    assert absence.seat.version.status is e.SeatStatus.SEARCHING
    assigned = await seats.assign(
        open_seat.id,
        seat_schemas.AssignRequest(base_version_no=absence.seat.version.version_no, employee_id=world.guards[2].id),
        commander,
        factory(commander),
        container,
    )
    assert assigned.version.source is e.VersionSource.MANUAL
    _, today_seat = await world.duty(days_ahead(0), code="D", employee=world.guards[2])
    attendance = await seats.attendance(
        today_seat.id,
        seat_schemas.AttendanceRequest(base_version_no=1, result=e.AttendanceResult.COMPLETED),
        commander,
        factory(commander),
        container,
    )
    assert attendance.replacement is None
    _, another = await world.duty(days_ahead(4))
    started = await seats.start_search(another.id, commander, factory(commander), container)
    assert started.stage is e.SearchStage.BOARD
    stopped = await searches.stop_search(started.search_id, commander, factory(commander), container)
    assert stopped.state is e.SearchState.CANCELLED
    listed_searches = await searches.list_searches(commander, factory(commander), container, None, 50)
    assert listed_searches
    got = await searches.get_search(listed_searches[0].search_id, commander, factory(commander), container)
    assert got.search.search_id == listed_searches[0].search_id
    assert all(c.employee_name for c in got.candidates) and all(o.employee_name for o in got.offers)  # ADR 0016
    cancelled = await duties.cancel_duty(another.duty_id, admin, factory(admin), container)
    assert cancelled.status is e.DutyStatus.CANCELLED

    assert (await settings.get_settings(admin, factory(admin), container)).planning_horizon_days == 28
    assert (
        await settings.put_settings(
            tenancy_schemas.SettingsPatch(planning_horizon_days=14), admin, factory(admin), container
        )
    ).planning_horizon_days == 14
    assert (await settings.get_policy(admin, factory(admin), container)).adjacent_mode is e.RuleMode.BLOCK
    assert (
        await settings.put_policy(
            tenancy_schemas.PolicyPatch(rest_mode=e.RuleMode.OFF), admin, factory(admin), container
        )
    ).rest_mode is e.RuleMode.OFF

    assert isinstance(await reports.staffing(owner, factory(owner), container, frm, to, None, None), list)
    assert isinstance(await reports.absences(owner, factory(owner), container, frm, to), list)
    assert (await reports.searches(owner, factory(owner), container, frm, to))["total"] >= 1
    json_response = await reports.hours(owner, factory(owner), container, frm, "json")
    xlsx_response = await reports.hours(owner, factory(owner), container, frm, "xlsx")
    assert json_response.status_code == 200 and xlsx_response.headers["content-disposition"].endswith('.xlsx"')
    async with container.uow(world.organization.id) as uow:
        created = await container.notifications.notify(
            uow,
            kind=e.NotificationKind.DIGEST,
            employee=await uow.employees.get_by_id(world.guards[0].id),  # type: ignore[arg-type]  # есть в мире
            params={"digest_date": "2026-09-08"},
            now=FROZEN_NOW,
        )
    unread = await me.notifications(guard, factory(guard), container, True, 10)
    assert [n.notification_id for n in unread] == [created[0].id]
    assert (await me.read_notification(created[0].id, guard, factory(guard), container)).ok
    detail_admin = await seats.get_seat(seat.id, admin, factory(admin), container)
    assert detail_admin.seat_id == seat.id
