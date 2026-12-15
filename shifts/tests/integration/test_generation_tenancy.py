"""Генерация нарядов (I8), сотрудники и логины, статусы, команды, допуски (I17), настройки."""

from datetime import date, timedelta
from uuid import uuid4

import pytest

from src.db import dto, enums as e
from src.exceptions import AlreadyExistsError, DomainValidationError, ForbiddenError, LoginExistsError, NotFoundError
from tests.conftest import FROZEN_NOW, World, days_ahead

pytestmark = pytest.mark.integration


async def setup_schedule(world: World, cycle: list[str], anchor: date, guards: list) -> None:
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        template = await world.container.staffing.create_template(uow, admin, name="2/2", cycle=cycle)
        for offset, guard in enumerate(guards):
            await world.container.staffing.create_assignment(
                uow,
                admin,
                employee_id=guard.id,
                template_id=template.id,
                resource_id=world.resource.id,
                anchor_date=anchor - timedelta(days=offset * 2),
                valid_from=anchor,
                valid_to=None,
            )


async def test_generation_is_idempotent_and_reports_conflicts(world: World):
    today = FROZEN_NOW.date()
    await setup_schedule(world, ["D", "D", "-", "-"], today, world.guards[:2])
    async with world.uow() as uow:
        report = await world.container.staffing.generate_duties(uow, world.organization.id, today)
        assert report.duties_created == 29 and report.seats_created == 29 and report.conflicts == []
        again = await world.container.staffing.generate_duties(uow, world.organization.id, today)
        assert again.duties_created == 0 and again.seats_created == 0
        pairs = await uow.seats.seats_with_duties(
            world.organization.id, start=FROZEN_NOW - timedelta(days=1), end=FROZEN_NOW + timedelta(days=30)
        )
        statuses = {seat.current_status for seat, _ in pairs}
        assert statuses <= {e.SeatStatus.PLANNED, e.SeatStatus.CONFIRMED}
        confirmed_today = [seat for seat, duty in pairs if duty.duty_date == today]
        assert confirmed_today and confirmed_today[0].current_status is e.SeatStatus.CONFIRMED  # до начала меньше lead
    # третий охранник на тот же ресурс с тем же якорем — конфликт по составу 1
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        template = (await uow.templates.list_by_org(world.organization.id))[0]
        await world.container.staffing.create_assignment(
            uow,
            admin,
            employee_id=world.guards[2].id,
            template_id=template.id,
            resource_id=world.resource.id,
            anchor_date=today,
            valid_from=today,
            valid_to=None,
        )
        report = await world.container.staffing.generate_duties(uow, world.organization.id, today)
        assert report.conflicts and report.seats_created == 0
        feed = await world.container.notifications.feed(uow, admin, unread_only=True, limit=50)
        assert any(n.kind is e.NotificationKind.SCHEDULE_CONFLICT for n in feed)


async def test_template_validation_and_assignment_overlap(world: World):
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        with pytest.raises(DomainValidationError):
            await world.container.staffing.create_template(uow, admin, name="bad", cycle=["-", "-"])
        template = await world.container.staffing.create_template(uow, admin, name="ok", cycle=["D", "X", "-", "-"])
        with pytest.raises(AlreadyExistsError):
            await world.container.staffing.create_template(uow, admin, name="ok", cycle=["D", "-"])
        with pytest.raises(DomainValidationError, match="без окна"):
            await world.container.staffing.create_assignment(
                uow,
                admin,
                employee_id=world.guards[0].id,
                template_id=template.id,
                resource_id=world.resource.id,
                anchor_date=days_ahead(0),
                valid_from=days_ahead(0),
                valid_to=None,
            )
        fixed = await world.container.staffing.update_template(
            uow, admin, template.id, dto.UpdateScheduleTemplateDTO(cycle=["D", "N", "-", "-"])
        )
        assert fixed.cycle == ["D", "N", "-", "-"]
        await world.container.staffing.create_assignment(
            uow,
            admin,
            employee_id=world.guards[0].id,
            template_id=template.id,
            resource_id=world.resource.id,
            anchor_date=days_ahead(0),
            valid_from=days_ahead(0),
            valid_to=None,
        )
        with pytest.raises(AlreadyExistsError, match="период"):
            await world.container.staffing.create_assignment(
                uow,
                admin,
                employee_id=world.guards[0].id,
                template_id=template.id,
                resource_id=world.resource.id,
                anchor_date=days_ahead(0),
                valid_from=days_ahead(10),
                valid_to=None,
            )
        with pytest.raises(DomainValidationError, match="valid_to"):
            await world.container.staffing.create_assignment(
                uow,
                admin,
                employee_id=world.guards[1].id,
                template_id=template.id,
                resource_id=world.resource.id,
                anchor_date=days_ahead(0),
                valid_from=days_ahead(5),
                valid_to=days_ahead(4),
            )
        with pytest.raises(ForbiddenError):
            await world.container.staffing.create_template(
                uow, world.actor(world.guards[0]), name="x", cycle=["D", "-"]
            )
        assert len(await world.container.staffing.list_templates(uow, admin)) == 1
        assert len(await world.container.staffing.list_assignments(uow, admin)) == 1


async def test_end_assignment_opens_future_seats(world: World):
    today = FROZEN_NOW.date()
    await setup_schedule(world, ["D", "D", "-", "-"], today, world.guards[:1])
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        await world.container.staffing.generate_duties(uow, world.organization.id, today)
        assignment = (await uow.assignments.list_by_org(world.organization.id))[0]
        ended = await world.container.staffing.end_assignment(uow, admin, assignment.id, today + timedelta(days=3))
        assert ended.valid_to == today + timedelta(days=3)
        pairs = await uow.seats.seats_with_duties(
            world.organization.id, start=FROZEN_NOW, end=FROZEN_NOW + timedelta(days=30)
        )
        after = [seat for seat, duty in pairs if duty.duty_date > today + timedelta(days=3)]
        before = [seat for seat, duty in pairs if duty.duty_date <= today + timedelta(days=3)]
        assert after and all(s.current_status in (e.SeatStatus.OPEN, e.SeatStatus.SEARCHING) for s in after)
        assert before and all(s.current_status in (e.SeatStatus.PLANNED, e.SeatStatus.CONFIRMED) for s in before)
        history = await uow.versions.history(after[0].id)
        assert history[-1].reason_code is e.ReasonCode.SCHEDULE_ENDED
        with pytest.raises(DomainValidationError):
            await world.container.staffing.end_assignment(uow, admin, assignment.id, today - timedelta(days=30))
        with pytest.raises(NotFoundError):
            await world.container.staffing.end_assignment(uow, admin, uuid4(), today)


async def test_status_change_team_leave_and_clearance_revoke_open_seats(world: World):
    _, s_future = await world.duty(days_ahead(2), employee=world.guards[0])
    _, s_past = await world.duty(days_ahead(0), code="D", employee=world.guards[0])
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        updated = await world.container.tenancy.update_employee(
            uow, admin, world.guards[0].id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.ON_LEAVE)
        )
        assert updated.status is e.EmployeeStatus.ON_LEAVE
        assert (await uow.seats.get_by_id(s_future.id)).current_status is e.SeatStatus.SEARCHING
        assert (
            await uow.seats.get_by_id(s_past.id)
        ).current_status is e.SeatStatus.PLANNED  # прошедшее не трогаем (I17)
        assert (await uow.versions.history(s_future.id))[-2].reason_code is e.ReasonCode.ON_LEAVE
        events = [row.event_type for row in await uow.outbox.get_all(limit=100)]
        assert "employee.status_changed" in events
        dismissed = await world.container.tenancy.update_employee(
            uow, admin, world.guards[0].id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.DISMISSED)
        )
        assert dismissed.dismissed_at == FROZEN_NOW.date()
    _, s_team = await world.duty(days_ahead(3), employee=world.guards[1])
    async with world.uow() as uow:
        await world.container.tenancy.remove_member(uow, admin, world.team.id, world.guards[1].id)
        assert (await uow.seats.get_by_id(s_team.id)).current_status is e.SeatStatus.SEARCHING
        with pytest.raises(NotFoundError):
            await world.container.tenancy.remove_member(uow, admin, world.team.id, world.guards[1].id)
    _, s_clear = await world.duty(days_ahead(4), employee=world.guards[2])
    async with world.uow() as uow:
        await world.container.staffing.revoke_clearance(
            uow, admin, employee_id=world.guards[2].id, site_id=world.site.id
        )
        assert (
            await uow.seats.get_by_id(s_clear.id)
        ).current_status is e.SeatStatus.OPEN  # 4 дня > горизонт → без поиска
        assert (await uow.versions.history(s_clear.id))[-1].reason_code is e.ReasonCode.CLEARANCE_REVOKED
        with pytest.raises(NotFoundError):
            await world.container.staffing.revoke_clearance(
                uow, admin, employee_id=world.guards[2].id, site_id=world.site.id
            )


async def test_login_issue_reset_and_guards(world: World):
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        newcomer_row = await world.container.tenancy.create_employee(
            uow,
            admin,
            dto.CreateEmployeeDTO(organization_id=world.organization.id, full_name="Новый", role=e.EmployeeRole.GUARD),
        )
        newcomer_id = newcomer_row.id
        employee, password = await world.container.tenancy.issue_login(uow, admin, newcomer_id, "novyi")
        assert employee.login == "novyi" and employee.idp_subject and len(password) == 12
        assert world.container.identity.users["zarya.novyi"] == employee.idp_subject  # type: ignore[attr-defined]
        with pytest.raises(LoginExistsError):
            await world.container.tenancy.issue_login(uow, admin, newcomer_id, "again")
        other_row = await world.container.tenancy.create_employee(
            uow,
            admin,
            dto.CreateEmployeeDTO(organization_id=world.organization.id, full_name="Ещё", role=e.EmployeeRole.GUARD),
        )
        other_id = other_row.id
        # то же имя пользователя в Keycloak уже есть — находим существующего, но login занят в организации
        with pytest.raises(AlreadyExistsError):
            await world.container.tenancy.issue_login(uow, admin, other_id, "novyi")
    async with world.uow() as uow:
        reset = await world.container.tenancy.reset_password(uow, admin, newcomer_id)
        assert len(reset) == 12
        with pytest.raises(NotFoundError):
            await world.container.tenancy.reset_password(uow, admin, other_id)
        with pytest.raises(ForbiddenError):
            await world.container.tenancy.reset_password(uow, world.actor(world.guards[0]), newcomer_id)
        with pytest.raises(DomainValidationError):
            await world.container.tenancy.update_employee(uow, admin, newcomer_id, dto.UpdateEmployeeDTO(login="x"))
        with pytest.raises(DomainValidationError):
            await world.container.tenancy.create_employee(
                uow, admin, dto.CreateEmployeeDTO(organization_id=uuid4(), full_name="x", role=e.EmployeeRole.GUARD)
            )
        with pytest.raises(DomainValidationError):
            await world.container.tenancy.create_employee(
                uow,
                admin,
                dto.CreateEmployeeDTO(organization_id=world.organization.id, full_name="x", role=e.EmployeeRole.OWNER),
            )
        page = await world.container.tenancy.list_employees(
            uow, admin, role=e.EmployeeRole.GUARD, status=None, after=None, limit=2
        )
        assert len(page) == 2
        rest = await world.container.tenancy.list_employees(
            uow, admin, role=e.EmployeeRole.GUARD, status=e.EmployeeStatus.ACTIVE, after=page[-1].id, limit=10
        )
        assert len(rest) == 3
        with pytest.raises(NotFoundError):
            await world.container.tenancy.get_employee(uow, admin, uuid4())


async def test_settings_and_policy_validation(world: World):
    admin, guard = world.actor(world.admin), world.actor(world.guards[0])
    async with world.uow() as uow:
        settings = await world.container.tenancy.get_settings(uow, admin)
        assert settings.search_mode is e.SearchMode.BOARD_ONLY
        with pytest.raises(DomainValidationError, match="B-3"):
            await world.container.tenancy.update_settings(
                uow, admin, dto.UpdateOrganizationSettingsDTO(search_mode=e.SearchMode.FULL)
            )
        with pytest.raises(DomainValidationError, match="deadline"):
            await world.container.tenancy.update_settings(
                uow, admin, dto.UpdateOrganizationSettingsDTO(confirmation_deadline_hours=20)
            )
        with pytest.raises(DomainValidationError, match="escalate"):
            await world.container.tenancy.update_settings(
                uow, admin, dto.UpdateOrganizationSettingsDTO(escalate_before_hours=6)
            )
        updated = await world.container.tenancy.update_settings(
            uow, admin, dto.UpdateOrganizationSettingsDTO(planning_horizon_days=14, attendance_auto_complete_hours=2)
        )
        assert updated.planning_horizon_days == 14 and updated.updated_by == world.admin.id
        policy = await world.container.tenancy.update_policy(
            uow, admin, dto.UpdateLaborPolicyDTO(rest_mode=e.RuleMode.OFF)
        )
        assert (
            policy.rest_mode is e.RuleMode.OFF
            and (await world.container.tenancy.get_policy(uow, admin)).rest_mode is e.RuleMode.OFF
        )
        with pytest.raises(ForbiddenError):
            await world.container.tenancy.get_settings(uow, guard)
        audits = await uow.audit.get_all(limit=100)
        assert any(a.entity is e.AuditEntity.ORGANIZATION_SETTINGS for a in audits) and any(
            a.entity is e.AuditEntity.LABOR_POLICY for a in audits
        )


async def test_teams_channels_and_link_codes(world: World):
    admin, commander, guard = world.actor(world.admin), world.actor(world.commander), world.actor(world.guards[0])
    async with world.uow() as uow:
        with pytest.raises(AlreadyExistsError):
            await world.container.tenancy.create_team(uow, admin, name="Команда А", commander_id=world.commander.id)
        with pytest.raises(DomainValidationError):
            await world.container.tenancy.create_team(uow, guard, name="Своя", commander_id=None)
        with pytest.raises(DomainValidationError):
            await world.container.tenancy.create_team(uow, admin, name="Плохая", commander_id=world.guards[0].id)
        with pytest.raises(DomainValidationError):
            await world.container.tenancy.create_team(uow, commander, name="Чужая", commander_id=world.admin.id)
        own = await world.container.tenancy.create_team(uow, commander, name="Команда Б", commander_id=None)
        assert own.commander_id == world.commander.id
        own_id = own.id
        renamed = await world.container.tenancy.update_team(uow, commander, own_id, dto.UpdateTeamDTO(name="Команда В"))
        assert renamed.name == "Команда В"
        with pytest.raises(DomainValidationError):
            await world.container.tenancy.update_team(
                uow, commander, own_id, dto.UpdateTeamDTO(commander_id=world.admin.id)
            )
        with pytest.raises(AlreadyExistsError):
            await world.container.tenancy.update_team(uow, admin, own_id, dto.UpdateTeamDTO(name="Команда А"))
        with pytest.raises(AlreadyExistsError):
            await world.container.tenancy.add_member(uow, admin, own_id, world.guards[0].id)  # уже в команде А
        with pytest.raises(NotFoundError):
            await world.container.tenancy.add_member(uow, admin, own_id, uuid4())
        resources = await world.container.tenancy.set_team_resources(uow, admin, own_id, [world.resource.id])
        assert resources[0].team_id == own_id
        assert (await world.container.tenancy.set_team_resources(uow, admin, world.team.id, [])) == []
        with pytest.raises(NotFoundError):
            await world.container.tenancy.set_team_resources(uow, admin, own_id, [uuid4()])
        teams_for_guard = await world.container.tenancy.list_teams(uow, guard)
        assert [t.id for t in teams_for_guard] == [world.team.id]
        assert len(await world.container.tenancy.list_teams(uow, commander)) == 2
        assert len(await world.container.tenancy.team_members(uow, guard, world.team.id)) == 3
        with pytest.raises(NotFoundError):
            await world.container.tenancy.team_members(uow, guard, own_id)
        with pytest.raises(ForbiddenError):
            await world.container.tenancy.update_team(
                uow, world.actor(world.guards[1]), own_id, dto.UpdateTeamDTO(name="x")
            )
        # каналы
        code = await world.container.tenancy.issue_link_code(uow, guard, e.ChannelKind.TELEGRAM)
        assert len(code.code) == 6 and await uow.link_codes.active_by_code(code.code, FROZEN_NOW) is not None
        with pytest.raises(DomainValidationError):
            await world.container.tenancy.issue_link_code(uow, guard, e.ChannelKind.EMAIL)
        channel = await world.container.tenancy.set_email(uow, guard, "g@test.local")
        assert channel.kind is e.ChannelKind.EMAIL
        again = await world.container.tenancy.set_email(uow, guard, "g2@test.local")
        assert again.address == "g2@test.local"
        with pytest.raises(AlreadyExistsError):
            await world.container.tenancy.set_email(uow, world.actor(world.guards[1]), "g2@test.local")
        assert len(await world.container.tenancy.list_channels(uow, guard)) == 1
        await world.container.tenancy.remove_channel(uow, guard, e.ChannelKind.EMAIL)
        with pytest.raises(NotFoundError):
            await world.container.tenancy.remove_channel(uow, guard, e.ChannelKind.EMAIL)


async def test_sites_resources_windows_clearances_validation(world: World):
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        with pytest.raises(AlreadyExistsError):
            await world.container.staffing.create_site(uow, admin, name="Заря", address=None, timezone=None)
        with pytest.raises(DomainValidationError):
            await world.container.staffing.create_site(uow, admin, name="Луна", address=None, timezone="Moon/Base")
        site = await world.container.staffing.create_site(
            uow, admin, name="Север", address="ул. 1", timezone="Asia/Yekaterinburg"
        )
        site_id = site.id
        renamed = await world.container.staffing.update_site(uow, admin, site_id, dto.UpdateSiteDTO(name="Север-2"))
        assert renamed.name == "Север-2" and len(await world.container.staffing.list_sites(uow, admin)) == 2
        with pytest.raises(AlreadyExistsError):
            await world.container.staffing.update_site(uow, admin, site_id, dto.UpdateSiteDTO(name="Заря"))
        with pytest.raises(NotFoundError):
            await world.container.staffing.update_site(uow, admin, uuid4(), dto.UpdateSiteDTO(name="x"))
        with pytest.raises(NotFoundError):
            await world.container.staffing.create_resource(
                uow, admin, site_id=uuid4(), kind=e.ResourceKind.POST, name="x", headcount=1, team_id=None
            )
        with pytest.raises(NotFoundError):
            await world.container.staffing.create_resource(
                uow, admin, site_id=site_id, kind=e.ResourceKind.POST, name="x", headcount=1, team_id=uuid4()
            )
        car = await world.container.staffing.create_resource(
            uow, admin, site_id=site_id, kind=e.ResourceKind.VEHICLE, name="ГБР-1", headcount=2, team_id=None
        )
        car_id = car.id
        with pytest.raises(AlreadyExistsError):
            await world.container.staffing.create_resource(
                uow, admin, site_id=site_id, kind=e.ResourceKind.VEHICLE, name="ГБР-1", headcount=2, team_id=None
            )
        updated = await world.container.staffing.update_resource(
            uow, admin, car_id, dto.UpdateResourceDTO(team_id=world.team.id)
        )
        assert (
            updated.team_id == world.team.id
            and len(await world.container.staffing.list_resources(uow, admin, site_id=site_id)) == 1
        )
        with pytest.raises(NotFoundError):
            await world.container.staffing.update_resource(uow, admin, car_id, dto.UpdateResourceDTO(team_id=uuid4()))
        with pytest.raises(NotFoundError):
            await world.container.staffing.update_resource(uow, admin, uuid4(), dto.UpdateResourceDTO(name="x"))
        with pytest.raises(DomainValidationError, match="повторяются"):
            await world.container.staffing.set_windows(
                uow,
                admin,
                car_id,
                [
                    dto.CreateShiftWindowDTO(
                        organization_id=world.organization.id,
                        resource_id=car_id,
                        code="D",
                        starts_local=__import__("datetime").time(8),
                        paid_minutes=1,
                    )
                ]
                * 2,
            )
        with pytest.raises(DomainValidationError, match="paid_minutes"):
            await world.container.staffing.set_windows(
                uow,
                admin,
                car_id,
                [
                    dto.CreateShiftWindowDTO(
                        organization_id=world.organization.id,
                        resource_id=car_id,
                        code="D",
                        starts_local=__import__("datetime").time(8),
                        duration_minutes=60,
                        paid_minutes=61,
                    )
                ],
            )
        with pytest.raises(NotFoundError):
            await world.container.staffing.set_windows(uow, admin, uuid4(), [])
        windows = await world.container.staffing.set_windows(
            uow,
            admin,
            world.resource.id,
            [
                dto.CreateShiftWindowDTO(
                    organization_id=world.organization.id,
                    resource_id=world.resource.id,
                    code="D",
                    starts_local=__import__("datetime").time(9),
                    paid_minutes=700,
                )
            ],
        )
        assert (
            len(windows) == 1
            and windows[0].starts_local.hour == 9
            and len(await uow.windows.active_for(world.resource.id)) == 1
        )
        with pytest.raises(AlreadyExistsError):
            await world.container.staffing.grant_clearance(
                uow,
                admin,
                employee_id=world.guards[0].id,
                site_id=world.site.id,
                granted_at=date(2026, 1, 1),
                expires_at=None,
            )
        with pytest.raises(DomainValidationError):
            await world.container.staffing.grant_clearance(
                uow,
                admin,
                employee_id=world.guards[0].id,
                site_id=site_id,
                granted_at=date(2026, 5, 1),
                expires_at=date(2026, 4, 1),
            )
        with pytest.raises(NotFoundError):
            await world.container.staffing.grant_clearance(
                uow, admin, employee_id=uuid4(), site_id=site_id, granted_at=date(2026, 5, 1), expires_at=None
            )
        with pytest.raises(NotFoundError):
            await world.container.staffing.grant_clearance(
                uow,
                admin,
                employee_id=world.guards[0].id,
                site_id=uuid4(),
                granted_at=date(2026, 5, 1),
                expires_at=None,
            )
        with pytest.raises(ForbiddenError):
            await world.container.staffing.list_duty_seats(
                uow, world.actor(world.guards[0]), start=FROZEN_NOW, end=FROZEN_NOW, team_id=None, site_id=None
            )


async def test_auto_complete_and_provision_duplicates(world: World):
    _, seat = await world.duty(days_ahead(0), code="D", employee=world.guards[0])
    async with world.uow() as uow:
        assert await world.container.staffing.auto_complete(uow, world.organization.id) == 0  # настройка выключена
        await uow.settings.update(
            world.organization.id, dto.UpdateOrganizationSettingsDTO(attendance_auto_complete_hours=1)
        )
    async with world.uow() as uow:
        assert await world.container.staffing.auto_complete(uow, world.organization.id) == 0  # смена ещё идёт
    import src.services.staffing_service as ss

    later = FROZEN_NOW + timedelta(hours=12)
    original = ss.utc_now
    ss.utc_now = lambda: later  # type: ignore[assignment]
    try:
        async with world.uow() as uow:
            assert await world.container.staffing.auto_complete(uow, world.organization.id) == 1
            assert (await uow.seats.get_by_id(seat.id)).current_status is e.SeatStatus.COMPLETED
    finally:
        ss.utc_now = original  # type: ignore[assignment]
    async with world.container.uow(bypass_rls=True) as uow:
        with pytest.raises(AlreadyExistsError):
            await world.container.tenancy.provision_organization(uow, slug="zarya", name="x", timezone="Europe/Moscow")
        with pytest.raises(DomainValidationError):
            await world.container.tenancy.provision_organization(uow, slug="new", name="x", timezone="Nowhere/City")


async def test_regeneration_preserves_decline_without_false_conflict(world: World):
    day = days_ahead(1)
    await setup_schedule(world, ["D", "-"], day, world.guards[:1])
    async with world.uow() as uow:
        await world.container.staffing.generate_duties(uow, world.organization.id, day)
        duty = await uow.duties.find(world.resource.id, day, "D")
        (seat,) = await uow.seats.by_duty(duty.id)
        opened, _ = await world.container.staffing.decline(
            uow,
            world.actor(world.guards[0]),
            seat.id,
            base_version_no=1,
            reason_code=e.ReasonCode.SICK,
            comment=None,
        )
    async with world.uow() as uow:
        again = await world.container.staffing.generate_duties(uow, world.organization.id, day)
        assert not again.conflicts and not again.seats_created
        current = await uow.seats.get_by_id(seat.id)
        assert current.current_employee_id is None and current.current_status == opened.version.status
