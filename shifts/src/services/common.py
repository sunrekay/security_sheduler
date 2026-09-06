"""Актор запроса, проверки области и утилиты, общие для сервисов."""

from __future__ import annotations

import secrets
import string
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from src.db import enums as e, models as m
from src.db.uow import ShiftsUnitOfWork
from src.exceptions import AlreadyExistsError, DomainValidationError, ForbiddenError

ADMIN_ROLES = (e.EmployeeRole.ADMIN, e.EmployeeRole.OWNER)


@dataclass(frozen=True)
class Actor:
    """Сотрудник, от имени которого выполняется операция. None в сервисах — система (worker, cron)."""

    employee_id: UUID
    organization_id: UUID
    role: e.EmployeeRole
    is_schedulable: bool

    @property
    def is_admin(self) -> bool:
        return self.role in ADMIN_ROLES

    @property
    def is_commander(self) -> bool:
        return self.role is e.EmployeeRole.COMMANDER


def require_admin(actor: Actor) -> None:
    if not actor.is_admin:
        raise ForbiddenError("требуется роль admin или owner")


async def commanded_resource_ids(uow: ShiftsUnitOfWork, actor: Actor) -> set[UUID] | None:
    """None — вся организация (admin/owner); иначе ресурсы команд, которыми командует актор."""
    if actor.is_admin:
        return None
    team_ids = await uow.teams.commanded_by(actor.employee_id)
    return set(await uow.resources.ids_of_teams(team_ids))


async def subordinate_ids(uow: ShiftsUnitOfWork, actor: Actor) -> set[UUID] | None:
    """None — вся организация (admin/owner); иначе сотрудники команд, которыми командует актор (ADR 0021)."""
    if actor.is_admin:
        return None
    team_ids = await uow.teams.commanded_by(actor.employee_id)
    out: set[UUID] = set()
    for team_id in team_ids:
        out |= {member.employee_id for member in await uow.team_members.members_of(team_id)}
    out.discard(actor.employee_id)
    return out


async def require_seat_scope(uow: ShiftsUnitOfWork, actor: Actor, seat: m.Seat, duty: m.Duty) -> None:
    """Место в области командира: пост его команды, либо его подчинённый на месте (текущий или последний у
    свободного места) — ADR 0021."""
    resources = await commanded_resource_ids(uow, actor)
    if resources is None or duty.resource_id in resources:
        return
    people = await subordinate_ids(uow, actor) or set()
    if seat.current_employee_id in people:
        return
    if seat.current_employee_id is None:
        last = await uow.versions.last_employee_of({seat.id})
        if last.get(seat.id) in people:
            return
    raise ForbiddenError("место вне области командира")


async def require_team_scope(uow: ShiftsUnitOfWork, actor: Actor, team_id: UUID) -> None:
    if actor.is_admin:
        return
    if team_id not in set(await uow.teams.commanded_by(actor.employee_id)):
        raise ForbiddenError("команда вне области командира")


_ALPHABET = string.ascii_letters + string.digits


PASSWORD_MIN, PASSWORD_MAX = 8, 64  # политика realm: length(8) and digits(1) and lowerCase(1)


def validate_password(password: str) -> str:
    """Проверка до обращения в Keycloak: та же политика, что в realm, чтобы отказ был доменным, а не 502."""
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise DomainValidationError(f"пароль: длина {PASSWORD_MIN}..{PASSWORD_MAX} символов")
    if not any(c.isdigit() for c in password) or not any(c.islower() for c in password):
        raise DomainValidationError("пароль: нужна хотя бы одна цифра и одна строчная буква")
    if any(c.isspace() for c in password):
        raise DomainValidationError("пароль: без пробелов")
    return password


def new_password(length: int = 12) -> str:
    """Пароль первого входа: буквы и цифры по политике realm; показывается администратору один раз."""
    while True:
        candidate = "".join(secrets.choice(_ALPHABET) for _ in range(length))
        if any(c.isdigit() for c in candidate) and any(c.islower() for c in candidate):  # как validate_password
            return candidate


def new_link_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


@asynccontextmanager
async def unique_guard(
    uow: ShiftsUnitOfWork, field: str, message: str = "нарушение уникальности"
) -> AsyncIterator[None]:
    """Вставка или обновление под SAVEPOINT: нарушение уникальности становится AlreadyExistsError, транзакция жива."""
    try:
        async with uow.session.begin_nested():
            yield
    except IntegrityError as exc:
        raise AlreadyExistsError(message, details={"field": field}) from exc
