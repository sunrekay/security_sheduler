"""Ядро мест на реальном PostgreSQL: версии, гонки, правила, изоляция RLS (I1, I2, I3, I4, I7)."""

import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db import dto, enums as e
from src.exceptions import (
    DomainValidationError,
    NotEligibleError,
    NotFoundError,
    RuleBlockedError,
    SeatStateConflictError,
    SeatTakenError,
)
from tests.conftest import FROZEN_NOW, World, days_ahead

pytestmark = pytest.mark.integration


async def test_versions_are_immutable(world: World):
    _, seat = await world.duty(days_ahead(2), employee=world.guards[0])
    async with world.uow() as uow:
        with pytest.raises(Exception, match="immutable"):
            await uow.session.execute(text("UPDATE seat_versions SET comment = 'x' WHERE seat_id = :s"), {"s": seat.id})
    async with world.uow() as uow:
        with pytest.raises(Exception, match="immutable"):
            await uow.session.execute(text("DELETE FROM seat_versions WHERE seat_id = :s"), {"s": seat.id})


async def test_book_updates_current_and_closes_search(world: World):
    _, seat = await world.duty(days_ahead(2))
    actor = world.actor(world.guards[0])
    async with world.uow() as uow:
        view = await world.container.staffing.book(uow, actor, seat.id, 1)
        assert view.version.status is e.SeatStatus.PLANNED and view.version.source is e.VersionSource.BOOKING
        current = await uow.seats.get_by_id(seat.id)
        latest = (await uow.versions.history(seat.id))[-1]
        assert current.current_version_id == latest.id and current.current_status is latest.status  # I2
        events = [row.event_type for row in await uow.outbox.get_all(limit=100)]
        assert "seat.assigned" in events
        workload = await uow.workloads.get_by_id(world.guards[0].id)
        assert workload is not None and workload.extra_shifts_in_period == 1


async def test_book_within_lead_is_confirmed(world: World):
    _, seat = await world.duty(days_ahead(0), code="N")  # сегодня 20:00 МСК, до начала < 18 ч
    async with world.uow() as uow:
        view = await world.container.staffing.book(uow, world.actor(world.guards[0]), seat.id, 1)
        assert view.version.status is e.SeatStatus.CONFIRMED


async def test_stale_version_and_taken(world: World):
    _, seat = await world.duty(days_ahead(2))
    async with world.uow() as uow:
        await world.container.staffing.book(uow, world.actor(world.guards[0]), seat.id, 1)
    async with world.uow() as uow:
        with pytest.raises(SeatTakenError):
            await world.container.staffing.book(uow, world.actor(world.guards[1]), seat.id, 1)
    _, open_seat = await world.duty(days_ahead(3))
    async with world.uow() as uow:
        with pytest.raises(SeatStateConflictError):
            await world.container.staffing.book(uow, world.actor(world.guards[1]), open_seat.id, 7)


async def test_booking_race_single_winner(world: World):
    """I4: N параллельных принятий одного места — ровно одна версия с сотрудником."""
    _, seat = await world.duty(days_ahead(2))

    async def attempt(i: int) -> str:
        try:
            async with world.uow() as uow:
                await world.container.staffing.book(uow, world.actor(world.guards[i]), seat.id, 1)
            return "won"
        except (SeatTakenError, SeatStateConflictError):
            return "lost"

    results = await asyncio.gather(*(attempt(i) for i in range(3)))
    assert sorted(results) == ["lost", "lost", "won"]
    async with world.uow() as uow:
        history = await uow.versions.history(seat.id)
        assert len(history) == 2 and history[-1].status is e.SeatStatus.PLANNED


async def test_same_employee_overlapping_seats_race(world: World):
    _, seat_a = await world.duty(days_ahead(2), code="D")
    async with world.uow() as uow:
        duty_b = await uow.duties.create(
            dto.CreateDutyDTO(
                organization_id=world.organization.id,
                resource_id=world.resource.id,
                window_code="X",
                duty_date=days_ahead(2),
                starts_at=FROZEN_NOW + timedelta(days=2, hours=2),
                ends_at=FROZEN_NOW + timedelta(days=2, hours=14),
                paid_minutes=660,
                required_headcount=1,
            )
        )
        seat_b, _ = await world.container.engine.create_first_version(
            uow,
            duty=duty_b,
            position=1,
            employee_id=None,
            status=e.SeatStatus.OPEN,
            source=e.VersionSource.TEMPLATE,
            now=FROZEN_NOW,
        )
        seat_b_id = seat_b.id

    async def attempt(seat_id):
        try:
            async with world.uow() as uow:
                await world.container.staffing.book(uow, world.actor(world.guards[0]), seat_id, 1)
            return "won"
        except (SeatTakenError, SeatStateConflictError, NotEligibleError, RuleBlockedError):
            return "lost"

    results = await asyncio.gather(attempt(seat_a.id), attempt(seat_b_id))
    assert sorted(results) == ["lost", "won"]


async def test_rules_block_and_warn_on_assign(world: World):
    await world.duty(days_ahead(2), code="D", employee=world.guards[0])
    _, s2 = await world.duty(days_ahead(2), code="N")  # вплотную к дневной смене того же охранника
    commander = world.actor(world.commander)
    async with world.uow() as uow:
        with pytest.raises(RuleBlockedError) as exc:
            await world.container.staffing.assign(
                uow, commander, s2.id, base_version_no=1, employee_id=world.guards[0].id, comment="x"
            )
        assert "R_ADJACENT" in exc.value.details["rules"]
    async with world.uow() as uow:
        await uow.labor_policies.update(world.organization.id, dto.UpdateLaborPolicyDTO(adjacent_mode=e.RuleMode.WARN))
    async with world.uow() as uow:
        with pytest.raises(DomainValidationError, match="comment"):
            await world.container.staffing.assign(
                uow, commander, s2.id, base_version_no=1, employee_id=world.guards[0].id, comment=None
            )
    async with world.uow() as uow:
        view = await world.container.staffing.assign(
            uow, commander, s2.id, base_version_no=1, employee_id=world.guards[0].id, comment="согласовано"
        )
        assert "R_ADJACENT" in view.version.rule_warnings and "R_REST" in view.version.rule_warnings


async def test_filters_on_assign(world: World):
    _, seat = await world.duty(days_ahead(2))
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        stranger = await uow.employees.create(
            dto.CreateEmployeeDTO(
                organization_id=world.organization.id, full_name="Без допуска", role=e.EmployeeRole.GUARD
            )
        )
        stranger_id = stranger.id
    async with world.uow() as uow:
        with pytest.raises(NotEligibleError) as exc:
            await world.container.staffing.assign(
                uow, admin, seat.id, base_version_no=1, employee_id=stranger_id, comment=None
            )
        assert exc.value.details["filters"] == ["F_CLEARANCE"]
    async with world.uow() as uow:
        with pytest.raises(NotFoundError):
            await world.container.staffing.assign(
                uow, admin, seat.id, base_version_no=1, employee_id=uuid4(), comment=None
            )


async def test_previous_occupant_returns_by_booking_but_is_not_a_candidate(world: World):
    """ADR 0015: бывший сотрудник места не кандидат поиска и не видит место на доске, но вернуться бронированием может."""
    _, seat = await world.duty(days_ahead(2), employee=world.guards[0])
    commander = world.actor(world.commander)
    async with world.uow() as uow:
        view, search = await world.container.staffing.report_absence(
            uow, commander, seat.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
        )
        assert view.version.status is e.SeatStatus.SEARCHING and search is not None
    async with world.uow() as uow:
        employee = await uow.employees.get_by_id(world.guards[0].id)
        pair = await uow.seats.with_duty(seat.id)
        assert employee is not None and pair is not None
        automatic = await world.container.staffing._engine.evaluate(uow, employee, *pair, automatic=True)
        assert "F_REPLACED" in automatic.excluded_by  # ADR 0018
        board = await world.container.staffing.board(
            uow, world.actor(world.guards[0]), start=FROZEN_NOW, end=FROZEN_NOW + timedelta(days=7)
        )
        assert board == []
    async with world.uow() as uow:
        returned = await world.container.staffing.book(
            uow, world.actor(world.guards[0]), seat.id, view.version.version_no
        )
        assert returned.version.employee_id == world.guards[0].id and returned.version.source is e.VersionSource.BOOKING
        refreshed = await uow.searches.get_by_id(search.id)
        assert refreshed.state is e.SearchState.FILLED and refreshed.close_reason is e.CloseReason.BOOKED


async def test_rls_isolation_direct_sql(world: World):
    """I7: чужой app.organization_id — ноль строк даже прямым SQL под ролью приложения."""
    await world.duty(days_ahead(2), employee=world.guards[0])
    async with world.container.uow(uuid4()) as uow:
        rows = (await uow.session.execute(text("SELECT count(*) FROM seats"))).scalar_one()
        assert rows == 0
        rows = (await uow.session.execute(text("SELECT count(*) FROM employees"))).scalar_one()
        assert rows == 0
    async with world.uow() as uow:
        assert (await uow.session.execute(text("SELECT count(*) FROM seats"))).scalar_one() == 1
    async with world.container.uow(bypass_rls=True) as uow:
        assert (await uow.session.execute(text("SELECT count(*) FROM organizations"))).scalar_one() == 1
