"""ADR 0019: повторная выдача допуска возвращает сотрудника на места, открытые отзывом и ещё свободные."""

import pytest

from src.db import dto, enums as e
from tests.conftest import FROZEN_NOW, World, days_ahead

pytestmark = pytest.mark.integration

OCCUPIED = (e.SeatStatus.PLANNED, e.SeatStatus.CONFIRMED)


async def test_regranted_clearance_restores_only_seats_opened_by_revocation(world: World):
    admin = world.actor(world.admin)
    guard = world.guards[0]
    _, revoked_seat = await world.duty(days_ahead(2), employee=guard)  # откроется отзывом — вернётся
    _, declined_seat = await world.duty(days_ahead(3), employee=guard)  # откроется отказом — не вернётся
    _, other_seat = await world.duty(days_ahead(4), employee=world.guards[1])  # чужое место — не трогаем
    async with world.uow() as uow:
        await world.container.staffing.decline(
            uow, world.actor(guard), declined_seat.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
        )
        await world.container.staffing.report_absence(
            uow,
            world.actor(world.commander),
            other_seat.id,
            base_version_no=1,
            reason_code=e.ReasonCode.SICK,
            comment=None,
        )
        await world.container.staffing.revoke_clearance(uow, admin, employee_id=guard.id, site_id=world.site.id)
        assert (await uow.seats.get_by_id(revoked_seat.id)).current_employee_id is None
    async with world.uow() as uow:
        grant = await world.container.staffing.grant_clearance(
            uow, admin, employee_id=guard.id, site_id=world.site.id, granted_at=FROZEN_NOW.date(), expires_at=None
        )
        assert grant.restored_seats == 1 and grant.clearance.site_id == world.site.id
        back = await uow.seats.get_by_id(revoked_seat.id)
        assert back.current_employee_id == guard.id and back.current_status in OCCUPIED
        last = (await uow.versions.history(revoked_seat.id))[-1]
        assert last.source is e.VersionSource.MANUAL and last.comment == "допуск возвращён"
        assert await uow.searches.active_for_seat(revoked_seat.id) is None  # поиск закрыт назначением
        assert (await uow.seats.get_by_id(declined_seat.id)).current_employee_id is None
        assert (await uow.seats.get_by_id(other_seat.id)).current_employee_id is None


async def test_regrant_skips_seats_the_employee_cannot_take(world: World):
    """Пересечение или статус: место остаётся открытым, командир назначит вручную."""
    admin = world.actor(world.admin)
    guard = world.guards[0]
    _, seat = await world.duty(days_ahead(2), employee=guard)
    async with world.uow() as uow:
        await world.container.staffing.revoke_clearance(uow, admin, employee_id=guard.id, site_id=world.site.id)
        await world.container.tenancy.update_employee(
            uow, admin, guard.id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.ON_LEAVE)
        )
    async with world.uow() as uow:
        grant = await world.container.staffing.grant_clearance(
            uow, admin, employee_id=guard.id, site_id=world.site.id, granted_at=FROZEN_NOW.date(), expires_at=None
        )
        assert grant.restored_seats == 0
        assert (await uow.seats.get_by_id(seat.id)).current_employee_id is None
