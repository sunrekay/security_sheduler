"""Сводки владельца и задания cron с реальной блокировкой Redis."""

from datetime import timedelta

import pytest

from src.cron import jobs
from src.db import dto, enums as e
from src.exceptions import DomainValidationError, ForbiddenError
from tests.conftest import FROZEN_NOW, World, days_ahead

pytestmark = pytest.mark.integration


async def test_reports_content(world: World):
    _, planned = await world.duty(days_ahead(1), employee=world.guards[0])
    _, absent = await world.duty(days_ahead(2), employee=world.guards[1])
    _, night = await world.duty(days_ahead(0), code="N", employee=world.guards[2])
    commander, owner = world.actor(world.commander), world.actor(world.owner)
    async with world.uow() as uow:
        await world.container.staffing.report_absence(
            uow, commander, absent.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
        )
    async with world.uow() as uow:
        current_no = (await uow.versions.history(absent.id))[-1].version_no
        await world.container.staffing.book(uow, world.actor(world.guards[0]), absent.id, current_no)
    async with world.uow() as uow:
        staffing = await world.container.reporting.staffing(
            uow, owner, start=days_ahead(0), end=days_ahead(3), team_id=None, site_id=None
        )
        totals = {row["date"]: row for row in staffing}
        assert totals[days_ahead(2).isoformat()]["replaced"] == 1 and totals[days_ahead(1).isoformat()]["staffed"] == 1
        assert totals[days_ahead(1).isoformat()]["resource_name"] == world.resource.name  # ADR 0016
        assert totals[days_ahead(1).isoformat()]["site_name"] == world.site.name
        by_team = await world.container.reporting.staffing(
            uow, commander, start=days_ahead(0), end=days_ahead(3), team_id=world.team.id, site_id=world.site.id
        )
        assert len(by_team) == 3
        absences = await world.container.reporting.absences(uow, owner, start=days_ahead(-1), end=days_ahead(3))
        assert (
            absences[0]["employee_id"] == str(world.guards[1].id)
            and absences[0]["employee_name"] == world.guards[1].full_name
            and absences[0]["over_12h"] == 1
            and absences[0]["reasons"] == {"sick": 1}
        )
        assert await world.container.reporting.absences(uow, commander, start=days_ahead(-1), end=days_ahead(3))
        searches = await world.container.reporting.searches(uow, owner, start=days_ahead(-1), end=days_ahead(3))
        assert (
            searches["total"] == 1
            and searches["close_reasons"] == {"booked": 1}
            and searches["median_fill_seconds"] == 0.0
        )
        hours = await world.container.reporting.hours(uow, owner, period_date=days_ahead(0))
        by_employee = {row["employee_id"]: row for row in hours}
        assert by_employee[str(world.guards[2].id)]["night_minutes"] == 480
        assert (
            by_employee[str(world.guards[0].id)]["extra_shifts"] == 1
            and by_employee[str(world.guards[0].id)]["paid_minutes"] == 1320
            and by_employee[str(world.guards[0].id)]["employee_name"] == world.guards[0].full_name
            and by_employee[str(world.guards[0].id)]["norm_minutes"] is None  # ADR 0020: календарь не загружен
            and by_employee[str(world.guards[0].id)]["delta_minutes"] is None
        )
        xlsx = world.container.reporting.hours_xlsx(hours)
        assert xlsx[:2] == b"PK"
        with pytest.raises(DomainValidationError):
            await world.container.reporting.staffing(
                uow, owner, start=days_ahead(3), end=days_ahead(0), team_id=None, site_id=None
            )
        with pytest.raises(ForbiddenError):
            await world.container.reporting.hours(uow, world.actor(world.guards[0]), period_date=days_ahead(0))
        with pytest.raises(ForbiddenError):
            await world.container.reporting.searches(
                uow, world.actor(world.guards[0]), start=days_ahead(0), end=days_ahead(0)
            )
        with pytest.raises(ForbiddenError):
            await world.container.reporting.absences(
                uow, world.actor(world.guards[0]), start=days_ahead(0), end=days_ahead(0)
            )
    assert planned is not None and night is not None


async def test_cron_jobs_end_to_end(world: World):
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        template = await world.container.staffing.create_template(uow, admin, name="2/2", cycle=["D", "D", "-", "-"])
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
        await uow.settings.update(
            world.organization.id, dto.UpdateOrganizationSettingsDTO(attendance_auto_complete_hours=1)
        )
    for name in (
        "generate_duties",
        "search_horizon_check",
        "auto_complete_attendance",
        "recalc_workloads",
        "daily_digest",
        "outbox_cleanup",
        "outbox_redrive",
    ):
        assert await jobs.run_job(world.container, name) == "ok"
    with pytest.raises(KeyError):
        await jobs.run_job(world.container, "nope")
    async with world.uow() as uow:
        pairs = await uow.seats.seats_with_duties(
            world.organization.id, start=FROZEN_NOW - timedelta(days=1), end=FROZEN_NOW + timedelta(days=30)
        )
        assert len(pairs) == 14  # 28 дней горизонта × 2/4 рабочих
        events = {row.event_type for row in await uow.outbox.get_all(limit=500)}
        assert {"search.horizon_check", "digest.daily"} <= events
    # блокировка занята — задание пропускается
    from sched_services.redis import lock_key

    key = lock_key("generate_duties", world.organization.id)
    token = await world.container.redis.lock.acquire(key, ttl_seconds=30)
    assert token is not None
    try:
        await jobs.generate_duties(world.container)
    finally:
        await world.container.redis.lock.release(key, token)
    org_id, without_owner = await jobs.provision_organization(world.container, slug="sever", name="Север")
    assert org_id is not None and without_owner is None
    _, owner = await jobs.provision_organization(world.container, slug="vostok", name="Восток", owner_login="owner")
    assert owner is not None and owner.username == "vostok.owner" and len(owner.password) >= 12
    credentials = await jobs.seed_demo(world.container, slug="demo", name="Демо", password="demo2026")
    assert {c.password for c in credentials} == {"demo2026"}
    assert [c.username for c in credentials][:3] == ["demo.owner", "demo.admin", "demo.commander"]
    assert len(credentials) == 3 + jobs.DEMO_GUARDS
    async with world.container.uow(bypass_rls=True) as uow:
        demo = await uow.organizations.find_one(slug="demo")
        assert demo is not None
        duties = [d for d in await uow.duties.get_all(limit=1000) if d.organization_id == demo.id]
        assert len(duties) >= 2 * 28  # два окна на горизонт планирования по умолчанию
        with_login = await uow.employees.with_login(demo.id)
    identity = world.container.identity
    assert demo.keycloak_org_id is not None
    members = await identity.list_members(demo.keycloak_org_id)
    assert members == {emp.idp_subject for emp in with_login}  # состав организации Keycloak синхронизирован
    identity.members[demo.keycloak_org_id].discard(with_login[0].idp_subject)  # type: ignore[attr-defined, index, arg-type]  # FakeIdentityAdmin
    await jobs.sync_organization_members(world.container)
    assert await identity.list_members(demo.keycloak_org_id) == members
    norms_path = __import__("pathlib").Path(__import__("tempfile").gettempdir()) / "norms.csv"
    norms_path.write_text("year,month,norm_minutes\n2026,9,10560\n2026,9,10560\n")
    assert await jobs.load_calendar_norms(world.container, path=str(norms_path)) == 2
    async with world.container.uow(bypass_rls=True) as uow:
        assert await uow.calendar_norms.norm_minutes("RU", 2026, [9]) == 10560
        assert await uow.calendar_norms.norm_minutes("RU", 2027, [1]) is None


def test_cron_cli_parser():
    from src.cron.run import parse

    args = parse(["provision_organization", "--slug", "x", "--name", "X", "--owner-login", "owner"])
    assert args.job == "provision_organization" and args.timezone == "Europe/Moscow" and args.owner_login == "owner"
    assert parse(["seed_demo", "--slug", "d", "--name", "D"]).owner_name == "Владелец"
    with pytest.raises(SystemExit):
        parse(["unknown_job"])
