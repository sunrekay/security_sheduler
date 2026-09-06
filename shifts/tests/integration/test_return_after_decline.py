"""ADR 0015: отказ обратим, пока место свободно — место остаётся в «своих» с absence, возврат = бронирование."""

from datetime import timedelta

import pytest

from src.db import enums as e, models as m
from src.exceptions import SeatTakenError
from src.services.views import SeatView
from tests.conftest import FROZEN_NOW, World, days_ahead

pytestmark = pytest.mark.integration

WEEK = {"start": FROZEN_NOW, "end": FROZEN_NOW + timedelta(days=7)}


async def mine(world: World, guard: m.Employee) -> list[SeatView]:
    async with world.uow() as uow:
        return await world.container.staffing.list_my_seats(uow, world.actor(guard), **WEEK)


async def test_declined_seat_stays_visible_until_taken(world: World):
    _, seat = await world.duty(days_ahead(3), employee=world.guards[0])
    me = world.actor(world.guards[0])
    async with world.uow() as uow:
        await world.container.staffing.decline(
            uow, me, seat.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment="температура"
        )
    views = await mine(world, world.guards[0])
    assert [v.seat_id for v in views] == [seat.id]
    declined = views[0]
    assert declined.version.employee_id is None and declined.version.status is e.SeatStatus.SEARCHING
    assert declined.replacement is True and declined.replaced_employee_name == world.guards[0].full_name
    assert declined.absence is not None
    assert declined.absence.reason_code is e.ReasonCode.SICK and declined.absence.comment == "температура"

    async with world.uow() as uow:  # возврат — обычное бронирование текущей версии
        returned = await world.container.staffing.book(uow, me, seat.id, declined.version.version_no)
    assert returned.version.employee_id == world.guards[0].id and returned.absence is None
    assert returned.replaced_employee_name is None  # вернулся сам — никого не заменяет
    assert returned.version.employee_name == world.guards[0].full_name  # ADR 0016: имя рядом с идентификатором
    assert returned.version.actor_name == world.guards[0].full_name
    assert [(v.seat_id, v.absence) for v in await mine(world, world.guards[0])] == [(seat.id, None)]

    async with world.uow() as uow:  # повторный отказ: две записи невыхода на место, показывается последняя
        await world.container.staffing.decline(
            uow, me, seat.id, base_version_no=returned.version.version_no, reason_code=e.ReasonCode.FAMILY, comment=None
        )
    views = await mine(world, world.guards[0])
    assert len(views) == 1 and views[0].absence is not None
    assert views[0].absence.reason_code is e.ReasonCode.FAMILY and views[0].absence.comment is None

    async with world.uow() as uow:  # место занял другой — из списка отказавшегося оно уходит
        await world.container.staffing.book(uow, world.actor(world.guards[1]), seat.id, views[0].version.version_no)
    assert await mine(world, world.guards[0]) == []
    async with world.uow() as uow:
        with pytest.raises(SeatTakenError):
            await world.container.staffing.book(uow, me, seat.id, views[0].version.version_no)
