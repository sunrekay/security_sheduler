"""DI-цепочка: get_container → сервисы → роутер; гард возвращает домен (Actor), не core."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request

from sched_services.jwt import CurrentClaims
from src.composition import AppContainer
from src.db import enums as e
from src.db.uow import ShiftsUnitOfWork
from src.exceptions import ForbiddenError
from src.services.common import Actor


def get_container(request: Request) -> AppContainer:
    """Core из app.state (собран в lifespan). Только для DI-провайдеров."""
    return request.app.state.container


Container = Annotated[AppContainer, Depends(get_container)]


async def get_actor(claims: CurrentClaims, container: Container) -> Actor:
    """Сотрудник по idp_subject; чтение под bypass RLS, потому что организация ещё не известна."""
    async with container.uow(bypass_rls=True) as uow:
        employee = await uow.employees.by_idp_subject(claims.sub)
    if employee is None:
        raise ForbiddenError("учётная запись не привязана к сотруднику", details={"reason": "NOT_A_MEMBER"})
    if employee.status in (e.EmployeeStatus.DISMISSED, e.EmployeeStatus.SUSPENDED):
        raise ForbiddenError("доступ приостановлен")
    return Actor(
        employee_id=employee.id,
        organization_id=employee.organization_id,
        role=employee.role,
        is_schedulable=employee.is_schedulable,
    )


CurrentActor = Annotated[Actor, Depends(get_actor)]

UowFactory = Callable[[], ShiftsUnitOfWork]


def get_uow_factory(container: Container, actor: CurrentActor) -> UowFactory:
    return lambda: container.uow(actor.organization_id)


Uow = Annotated[UowFactory, Depends(get_uow_factory)]
