"""ADR 0022: сводка подчинённого и кого можно поставить на место."""

from uuid import uuid4

import pytest

from src.api.routers import employees as employees_router, seats as seats_router
from src.cron import jobs
from src.db import dto, enums as e
from src.exceptions import ForbiddenError, NotFoundError
from tests.conftest import World, days_ahead
from tests.integration.test_gaps import other_commander
from tests.integration.test_gaps2 import factory

pytestmark = pytest.mark.integration


async def test_employee_summary_values_and_scope(world: World, tmp_path):
    norms = tmp_path / "norms.csv"
    norms.write_text("year,month,norm_minutes\n2026,9,10560\n")
    await jobs.load_calendar_norms(world.container, path=str(norms))
    guard = world.guards[0]
    commander, admin = world.actor(world.commander), world.actor(world.admin)
    stranger = await other_commander(world)
    _, soon = await world.duty(days_ahead(1), employee=guard)  # ждёт подтверждения в ближайшие 48 часов
    _, declined = await world.duty(days_ahead(3), employee=guard)  # отказ → место свободно
    _, yesterday = await world.duty(days_ahead(-1), employee=guard)  # неявка
    async with world.uow() as uow:
        await world.container.staffing.decline(
            uow, world.actor(guard), declined.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
        )
        await world.container.staffing.attendance(
            uow,
            commander,
            yesterday.id,
            base_version_no=1,
            result=e.AttendanceResult.NO_SHOW,
            search_replacement=False,
            comment=None,
        )
    async with world.uow() as uow:
        summary = await world.container.staffing.employee_summary(uow, commander, guard.id)
        assert summary.absences == 1 and summary.absences_under_2h == 0 and summary.last_absence_at is not None
        assert summary.no_shows == 1 and summary.declined_open == 1 and summary.unconfirmed_soon == 1
        assert summary.next_confirmation is not None and summary.next_confirmation.seat_id == soon.id
        assert summary.next_confirmation.due_at < summary.next_confirmation.starts_at
        assert summary.norm_minutes == 10560 and summary.load_percent is not None and summary.paid_minutes > 0
        assert summary.period_end > summary.period_start
        assert (
            await world.container.staffing.employee_summary(uow, world.actor(guard), guard.id)
        ).employee_id == guard.id
        with pytest.raises(ForbiddenError):
            await world.container.staffing.employee_summary(uow, world.actor(world.guards[1]), guard.id)
        with pytest.raises(ForbiddenError):
            await world.container.staffing.employee_summary(uow, stranger, guard.id)
        newcomer = await world.container.tenancy.create_employee(
            uow,
            admin,
            dto.CreateEmployeeDTO(organization_id=world.organization.id, full_name="Новый", role=e.EmployeeRole.GUARD),
        )
        fresh = await world.container.staffing.employee_summary(uow, admin, newcomer.id)
        assert fresh.paid_minutes == 0 and fresh.norm_minutes is None and fresh.next_confirmation is None
        with pytest.raises(NotFoundError):
            await world.container.staffing.employee_summary(uow, admin, uuid4())
    via_router = await employees_router.employee_summary(
        guard.id, commander, factory(world, commander), world.container
    )
    assert via_router.employee_id == guard.id and via_router.declined_open == 1


async def test_assignable_for_seat(world: World):
    guard0, guard1 = world.guards[0], world.guards[1]
    commander, admin = world.actor(world.commander), world.actor(world.admin)
    _, seat = await world.duty(days_ahead(2), employee=guard0)
    async with world.uow() as uow:
        await world.container.staffing.decline(
            uow, world.actor(guard0), seat.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
        )
    stranger = await other_commander(world)
    async with world.uow() as uow:
        rows = await world.container.staffing.assignable_for_seat(uow, commander, seat.id)
        by_id = {r.employee_id: r for r in rows}
        assert guard1.id in by_id and by_id[guard1.id].eligible
        assert guard0.id in by_id and by_id[guard0.id].eligible  # бывший сотрудник возвращается назначением (ADR 0015)
        assert world.commander.id not in by_id
        assert rows == sorted(rows, key=lambda r: (not r.eligible, len(r.warnings) > 0, r.full_name))
        everyone = await world.container.staffing.assignable_for_seat(uow, admin, seat.id)
        assert len(everyone) >= len(rows)
        with pytest.raises(ForbiddenError):
            await world.container.staffing.assignable_for_seat(uow, stranger, seat.id)
        with pytest.raises(ForbiddenError):
            await world.container.staffing.assignable_for_seat(uow, world.actor(guard1), seat.id)
        with pytest.raises(NotFoundError):
            await world.container.staffing.assignable_for_seat(uow, admin, uuid4())
    via_router = await seats_router.assignable(seat.id, commander, factory(world, commander), world.container)
    assert {r.employee_id for r in via_router} == set(by_id)
