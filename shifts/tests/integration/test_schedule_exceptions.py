"""ADR 0024: каталог окон, план назначения по дням и точечные правки дня с немедленным применением."""

from datetime import timedelta
from uuid import uuid4

import pytest

from src.db import enums as e
from src.exceptions import DomainValidationError, ForbiddenError, NotFoundError
from src.services.staffing_service import MAX_PLAN_DAYS
from tests.conftest import FROZEN_NOW, World, days_ahead

pytestmark = pytest.mark.integration

CYCLE = ["D", "D", "-", "-"]


async def _assignment(world: World, cycle: list[str] | None = None):
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        template = await world.container.staffing.create_template(uow, admin, name="2/2", cycle=cycle or CYCLE)
        return await world.container.staffing.create_assignment(
            uow,
            admin,
            employee_id=world.guards[0].id,
            template_id=template.id,
            resource_id=world.resource.id,
            anchor_date=FROZEN_NOW.date(),
            valid_from=FROZEN_NOW.date(),
            valid_to=None,
        )


async def test_window_catalog_lists_active_windows_with_names(world: World):
    async with world.uow() as uow:
        catalog = await world.container.staffing.list_windows(uow, world.actor(world.admin))
        assert {w.code for w in catalog} == {"D", "N"}
        day = next(w for w in catalog if w.code == "D")
        assert day.resource_name == "Пост 1" and day.site_name == "Заря" and day.duration_minutes == 720
        with pytest.raises(ForbiddenError):
            await world.container.staffing.list_windows(uow, world.actor(world.guards[0]))


async def test_plan_shows_cycle_days_and_existing_seats(world: World):
    assignment = await _assignment(world)
    admin = world.actor(world.admin)
    today = FROZEN_NOW.date()
    async with world.uow() as uow:
        await world.container.staffing.generate_duties(uow, world.organization.id, today)
        plan = await world.container.staffing.assignment_plan(
            uow, admin, assignment.id, start=today, end=today + timedelta(days=3)
        )
        assert [d.window_code for d in plan] == ["D", "D", None, None]
        assert [d.source for d in plan] == ["cycle"] * 4
        assert plan[0].seat_status is not None and plan[0].duty_id is not None  # смена уже создана
        assert plan[2].starts_at is None and plan[2].seat_id is None  # выходной
        assert plan[1].starts_at is not None and plan[1].ends_at > plan[1].starts_at
        with pytest.raises(DomainValidationError):
            await world.container.staffing.assignment_plan(
                uow, admin, assignment.id, start=today, end=today - timedelta(days=1)
            )
        with pytest.raises(DomainValidationError):
            await world.container.staffing.assignment_plan(
                uow, admin, assignment.id, start=today, end=today + timedelta(days=MAX_PLAN_DAYS)
            )
        with pytest.raises(NotFoundError):
            await world.container.staffing.assignment_plan(uow, admin, uuid4(), start=today, end=today)


async def test_exception_adds_work_day_and_removes_one(world: World):
    assignment = await _assignment(world)
    admin = world.actor(world.admin)
    today = FROZEN_NOW.date()
    work_day, off_day = days_ahead(2), days_ahead(1)  # по циклу: выходной и рабочий
    async with world.uow() as uow:
        await world.container.staffing.generate_duties(uow, world.organization.id, today)
        added = await world.container.staffing.set_exception(
            uow, admin, assignment.id, work_day, window_code="N", comment="подмена"
        )
        assert added.duties_created == 1 and added.seats_created == 1 and added.released_seats == 0
        duty = await uow.duties.find(world.resource.id, work_day, "N")
        assert duty is not None
        seats = await uow.seats.by_duty(duty.id)
        assert [s.current_employee_id for s in seats] == [world.guards[0].id]

        removed = await world.container.staffing.set_exception(
            uow, admin, assignment.id, off_day, window_code=None, comment="отгул"
        )
        assert removed.released_seats == 1 and removed.duties_created == 0
        freed = await uow.duties.find(world.resource.id, off_day, "D")
        assert freed is not None
        assert [s.current_employee_id for s in await uow.seats.by_duty(freed.id)] == [None]
        history = await uow.versions.history((await uow.seats.by_duty(freed.id))[0].id)
        assert history[-1].reason_code is e.ReasonCode.SCHEDULE_EXCEPTION or any(
            v.reason_code is e.ReasonCode.SCHEDULE_EXCEPTION for v in history
        )

        plan = await world.container.staffing.assignment_plan(
            uow, admin, assignment.id, start=today, end=today + timedelta(days=3)
        )
        assert [(d.day, d.window_code, d.source) for d in plan] == [
            (today, "D", "cycle"),
            (off_day, None, "exception"),
            (work_day, "N", "exception"),
            (days_ahead(3), None, "cycle"),
        ]
        assert plan[1].comment == "отгул" and plan[2].comment == "подмена"


async def test_exception_is_updated_and_dropped_back_to_cycle(world: World):
    assignment = await _assignment(world)
    admin = world.actor(world.admin)
    today = FROZEN_NOW.date()
    day = days_ahead(2)
    async with world.uow() as uow:
        await world.container.staffing.generate_duties(uow, world.organization.id, today)
        await world.container.staffing.set_exception(uow, admin, assignment.id, day, window_code="N", comment=None)
        again = await world.container.staffing.set_exception(
            uow, admin, assignment.id, day, window_code="D", comment="переиграли"
        )
        assert again.duties_created == 1 and again.window_code == "D"
        assert again.released_seats == 1  # со смены прежнего окна человека сняли
        rows = await uow.schedule_exceptions.in_range([assignment.id], today, days_ahead(10))
        assert len(rows) == 1 and rows[0].comment == "переиграли"

        dropped = await world.container.staffing.drop_exception(uow, admin, assignment.id, day)
        assert dropped.window_code is None and dropped.released_seats == 1  # по циклу это выходной
        assert await uow.schedule_exceptions.find_day(assignment.id, day) is None
        plan = await world.container.staffing.assignment_plan(uow, admin, assignment.id, start=day, end=day)
        assert plan[0].source == "cycle" and plan[0].window_code is None


async def test_exception_rejects_past_foreign_and_unknown_window(world: World):
    assignment = await _assignment(world)
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        with pytest.raises(DomainValidationError):  # прошлое правится через наряд
            await world.container.staffing.set_exception(
                uow, admin, assignment.id, days_ahead(-1), window_code="D", comment=None
            )
        with pytest.raises(DomainValidationError):  # окна X у ресурса нет
            await world.container.staffing.set_exception(
                uow, admin, assignment.id, days_ahead(2), window_code="X", comment=None
            )
        with pytest.raises(NotFoundError):
            await world.container.staffing.drop_exception(uow, admin, assignment.id, days_ahead(2))
        with pytest.raises(ForbiddenError):
            await world.container.staffing.set_exception(
                uow, world.actor(world.guards[0]), assignment.id, days_ahead(2), window_code="D", comment=None
            )


async def test_exception_outside_assignment_period_is_rejected(world: World):
    admin = world.actor(world.admin)
    today = FROZEN_NOW.date()
    async with world.uow() as uow:
        template = await world.container.staffing.create_template(uow, admin, name="краткий", cycle=CYCLE)
        assignment = await world.container.staffing.create_assignment(
            uow,
            admin,
            employee_id=world.guards[1].id,
            template_id=template.id,
            resource_id=world.resource.id,
            anchor_date=today,
            valid_from=today,
            valid_to=days_ahead(3),
        )
        with pytest.raises(DomainValidationError):
            await world.container.staffing.set_exception(
                uow, admin, assignment.id, days_ahead(9), window_code="D", comment=None
            )
        plan = await world.container.staffing.assignment_plan(
            uow, admin, assignment.id, start=today, end=days_ahead(10)
        )
        assert plan[-1].day == days_ahead(3)  # план обрезан концом назначения


async def test_generation_follows_exceptions(world: World):
    assignment = await _assignment(world)
    admin = world.actor(world.admin)
    today = FROZEN_NOW.date()
    async with world.uow() as uow:
        await world.container.staffing.set_exception(
            uow, admin, assignment.id, days_ahead(3), window_code="D", comment=None
        )
        await world.container.staffing.set_exception(
            uow, admin, assignment.id, days_ahead(1), window_code=None, comment=None
        )
        report = await world.container.staffing.generate_duties(uow, world.organization.id, today)
        assert await uow.duties.find(world.resource.id, days_ahead(3), "D") is not None  # правка стала нарядом
        empty = await uow.duties.find(world.resource.id, days_ahead(1), "D")
        assert empty is None or [s.current_employee_id for s in await uow.seats.by_duty(empty.id)] == [None]
        assert report.duties_created > 0
        repeat = await world.container.staffing.generate_duties(uow, world.organization.id, today)
        assert repeat.duties_created == 0  # генерация остаётся идемпотентной


async def test_exception_on_same_window_keeps_the_seat(world: World):
    """Правка на то же окно ничего не ломает: место сотрудника остаётся, версия не плодится."""
    assignment = await _assignment(world)
    admin = world.actor(world.admin)
    today = FROZEN_NOW.date()
    async with world.uow() as uow:
        await world.container.staffing.generate_duties(uow, world.organization.id, today)
        duty = await uow.duties.find(world.resource.id, days_ahead(1), "D")
        assert duty is not None
        seat = (await uow.seats.by_duty(duty.id))[0]
        versions_before = len(await uow.versions.history(seat.id))
        applied = await world.container.staffing.set_exception(
            uow, admin, assignment.id, days_ahead(1), window_code="D", comment=None
        )
        assert applied.released_seats == 0 and applied.duties_created == 0 and applied.seats_created == 0
        kept = await uow.seats.get_by_id(seat.id)
        assert kept.current_employee_id == world.guards[0].id
        assert len(await uow.versions.history(seat.id)) == versions_before
        assert await uow.schedule_exceptions.in_range([], today, days_ahead(3)) == []  # без назначений запроса нет
