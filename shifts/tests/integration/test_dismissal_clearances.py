"""ADR 0023: увольнение снимает действующие допуски, временные статусы их сохраняют."""

import pytest

from src.db import dto, enums as e
from src.exceptions import DomainValidationError
from tests.conftest import FROZEN_NOW, World

pytestmark = pytest.mark.integration


async def test_dismissal_revokes_clearances_and_leave_keeps_them(world: World):
    admin = world.actor(world.admin)
    guard = world.guards[0]
    async with world.uow() as uow:
        assert len(await uow.clearances.active_for_employee(guard.id)) == 1
        await world.container.tenancy.update_employee(
            uow, admin, guard.id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.ON_LEAVE)
        )
        assert len(await uow.clearances.active_for_employee(guard.id)) == 1  # отпуск временный
        await world.container.tenancy.update_employee(
            uow, admin, guard.id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.DISMISSED)
        )
        assert await uow.clearances.active_for_employee(guard.id) == []
        revocations = [
            row
            for row in await uow.audit.get_all(limit=200)
            if row.entity is e.AuditEntity.CLEARANCE and row.action == "delete"
        ]
        assert revocations and revocations[0].diff["reason"] == {"to": "dismissed"}
        await world.container.tenancy.update_employee(
            uow, admin, guard.id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.ACTIVE)
        )
        assert await uow.clearances.active_for_employee(guard.id) == []  # приём заново требует выдачи допуска
        assert len(await uow.clearances.active_for_employee(world.guards[1].id)) == 1  # чужие допуски не трогаем
        repeated = await world.container.tenancy.update_employee(
            uow, admin, guard.id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.DISMISSED)
        )
        assert repeated.dismissed_at == FROZEN_NOW.date()  # дата увольнения ставится один раз
        with pytest.raises(DomainValidationError):  # снятый допуск не возвращается через выдачу
            await world.container.staffing.grant_clearance(
                uow, admin, employee_id=guard.id, site_id=world.site.id, granted_at=FROZEN_NOW.date(), expires_at=None
            )


async def test_dismissal_without_clearances_is_a_no_op(world: World):
    """Увольнение сотрудника без допусков проходит без ошибок и ничего не отзывает."""
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        before = len([row for row in await uow.audit.get_all(limit=200) if row.entity is e.AuditEntity.CLEARANCE])
        dismissed = await world.container.tenancy.update_employee(
            uow, admin, world.owner.id, dto.UpdateEmployeeDTO(status=e.EmployeeStatus.DISMISSED)
        )
        assert dismissed.status is e.EmployeeStatus.DISMISSED
        after = [row for row in await uow.audit.get_all(limit=200) if row.entity is e.AuditEntity.CLEARANCE]
        assert len(after) == before
