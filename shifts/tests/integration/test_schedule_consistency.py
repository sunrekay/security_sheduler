from datetime import date, timedelta
from io import BytesIO

import pytest
from openpyxl import load_workbook

from src.db import dto, enums as e
from src.services import staffing_service
from src.services.seat_engine import period_end_for
from tests.conftest import FROZEN_NOW, World, days_ahead

pytestmark = pytest.mark.integration


async def test_night_remainder_survives_midnight_and_counts_completed_rest(
    world: World, monkeypatch: pytest.MonkeyPatch
):
    candidate, absent = world.guards[:2]
    day, _ = await world.duty(days_ahead(0), employee=candidate, status=e.SeatStatus.COMPLETED)
    night, seat = await world.duty(days_ahead(0), code="N", employee=absent)
    replacement_start = day.ends_at + timedelta(hours=3, minutes=55)
    monkeypatch.setattr(staffing_service, "utc_now", lambda: replacement_start)
    async with world.uow() as uow:
        await world.container.staffing.attendance(
            uow,
            world.actor(world.commander),
            seat.id,
            base_version_no=1,
            result=e.AttendanceResult.NO_SHOW,
            search_replacement=True,
            comment=None,
        )
    midnight = night.starts_at + timedelta(hours=4)
    monkeypatch.setattr(staffing_service, "utc_now", lambda: midnight)
    actor = world.actor(candidate)
    async with world.uow() as uow:
        fresh = await uow.seats.get_by_id(seat.id)
        evaluation = await world.container.engine.evaluate(uow, candidate, fresh, night, automatic=False)
        assert evaluation.rest_before_minutes == 235
        assert evaluation.eligible and "R_REST" in evaluation.warnings
        board = await world.container.staffing.board(uow, actor, start=midnight, end=night.ends_at)
        assert [row.seat_id for row in board] == [seat.id] and "R_REST" in board[0].warnings
        assert not await uow.seats.seats_with_duties(world.organization.id, start=midnight, end=night.ends_at)
        assert not await world.container.staffing.board(uow, actor, start=day.starts_at, end=midnight)
        monkeypatch.setattr(staffing_service, "utc_now", lambda: night.ends_at)
        assert not await world.container.staffing.board(uow, actor, start=midnight, end=midnight + timedelta(days=1))


async def test_workloads_and_reports_respect_calendar_and_incomplete_norms(world: World):
    guard = world.guards[0]
    owner = world.actor(world.owner)
    december = date(2026, 12, 31)
    await world.duty(december, code="N", employee=guard)
    await world.duty(date(2027, 1, 1), employee=guard)
    assert period_end_for(date(2024, 2, 1), e.AccountingPeriod.MONTH) == date(2024, 3, 1)
    assert period_end_for(date(2026, 10, 1), e.AccountingPeriod.QUARTER) == date(2027, 1, 1)
    assert period_end_for(date(2026, 1, 1), e.AccountingPeriod.YEAR) == date(2027, 1, 1)
    async with world.uow() as uow:
        await world.container.engine.recompute_workload(uow, guard.id, FROZEN_NOW.replace(month=12))
        workload = await uow.workloads.get_by_id(guard.id)
        assert workload.period_paid_minutes == workload.year_paid_minutes == 660
        rows = await world.container.reporting.hours(uow, owner, period_date=december)
        assert rows[0]["shift_minutes"] == 720 and rows[0]["paid_minutes"] == 660
        assert rows[0]["norm_minutes"] is None and rows[0]["delta_minutes"] is None
        sheet = load_workbook(BytesIO(world.container.reporting.hours_xlsx(rows))).active
        assert sheet["E2"].value == "Норма не задана" and sheet["F2"].value is None
        await uow.calendar_norms.upsert(dto.CreateCalendarNormDTO(country="RU", year=2026, month=12, norm_minutes=9000))
        assert await uow.calendar_norms.norm_minutes("RU", 2026, [10, 11, 12]) is None
        rows = await world.container.reporting.hours(uow, owner, period_date=december)
        assert rows[0]["norm_minutes"] == 9000 and rows[0]["delta_minutes"] == 660 - 9000
        assert load_workbook(BytesIO(world.container.reporting.hours_xlsx(rows))).active["E2"].value == 9000


async def test_each_search_remembers_occupant_and_return_is_not_a_replacement(world: World):
    first, second = world.guards[:2]
    day = days_ahead(1)
    _, seat = await world.duty(day, employee=first)
    version = 1
    searches = {}
    for previous, following in ((first, second), (second, first)):
        async with world.uow() as uow:
            opened, search = await world.container.staffing.report_absence(
                uow,
                world.actor(world.commander),
                seat.id,
                base_version_no=version,
                reason_code=e.ReasonCode.SICK,
                comment=None,
            )
            searches[search.id] = previous.full_name
        async with world.uow() as uow:
            booked = await world.container.staffing.book(
                uow, world.actor(following), seat.id, opened.version.version_no
            )
            version = booked.version.version_no
    async with world.uow() as uow:
        actor = world.actor(world.owner)
        listed = await world.container.outreach.list_searches(uow, actor, state=None, limit=10)
        assert {s.search_id: s.replaced_employee_name for s in listed} == searches
        rows = await world.container.reporting.staffing(uow, actor, start=day, end=day, team_id=None, site_id=None)
        assert rows[0]["staffed"] == 1 and rows[0]["replaced"] == 0
