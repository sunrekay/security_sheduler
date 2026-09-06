"""Разбор дат периода запроса: from/to как ISO-даты в часовом поясе организации."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from src.db.uow import ShiftsUnitOfWork
from src.exceptions import DomainValidationError, NotFoundError
from src.services.common import Actor
from src.services.schedule import zone

MAX_RANGE_DAYS = 92


async def range_for(uow: ShiftsUnitOfWork, actor: Actor, start: date, end: date) -> tuple[datetime, datetime]:
    if end < start:
        raise DomainValidationError("to раньше from")
    if (end - start).days > MAX_RANGE_DAYS:
        raise DomainValidationError(f"интервал больше {MAX_RANGE_DAYS} дней")
    organization = await uow.organizations.get_by_id(actor.organization_id)
    if organization is None:  # pragma: no cover  # актор принадлежит существующей организации
        raise NotFoundError("organization")
    tz = zone(organization.timezone)
    return (
        datetime.combine(start, time(0, 0), tzinfo=tz),
        datetime.combine(end + timedelta(days=1), time(0, 0), tzinfo=tz),
    )
