"""Представления для API: место с нарядом и версией. Сборка пачками, без N+1."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from src.db import enums as e, models as m
from src.db.uow import ShiftsUnitOfWork


@dataclass(frozen=True)
class DutyView:
    duty_id: UUID
    site_id: UUID
    site_name: str
    timezone: str  # IANA-зона объекта: в ней клиент показывает время смены
    resource_id: UUID
    resource_name: str
    resource_kind: e.ResourceKind
    window_code: str
    starts_at: datetime
    ends_at: datetime
    paid_minutes: int
    status: e.DutyStatus
    required_headcount: int


@dataclass(frozen=True)
class VersionView:
    version_no: int
    status: e.SeatStatus
    employee_id: UUID | None
    source: e.VersionSource
    reason_code: e.ReasonCode | None
    comment: str | None
    rule_warnings: list[str]
    effective_from: datetime | None
    created_at: datetime
    actor_employee_id: UUID | None


@dataclass(frozen=True)
class SeatView:
    seat_id: UUID
    duty: DutyView
    position: int
    version: VersionView
    warnings: list[str] = field(default_factory=list)
    replacement: bool = False  # место уже кем-то занималось: внеплановая смена (отказ, невыход), не дыра графика


def version_view(version: m.SeatVersion, *, hide_employee: bool = False) -> VersionView:
    return VersionView(
        version_no=version.version_no,
        status=version.status,
        employee_id=None if hide_employee else version.employee_id,
        source=version.source,
        reason_code=version.reason_code,
        comment=version.comment,
        rule_warnings=list(version.rule_warnings or []),
        effective_from=version.effective_from,
        created_at=version.created_at,
        actor_employee_id=None if hide_employee else version.actor_employee_id,
    )


async def duty_views(uow: ShiftsUnitOfWork, duties: list[m.Duty]) -> dict[UUID, DutyView]:
    resources = {r.id: r for r in await uow.resources.by_ids({d.resource_id for d in duties})}
    sites = {s.id: s for s in await uow.sites.by_ids({r.site_id for r in resources.values()})}
    out: dict[UUID, DutyView] = {}
    for duty in duties:
        resource = resources[duty.resource_id]
        site = sites[resource.site_id]
        out[duty.id] = DutyView(
            duty_id=duty.id,
            site_id=site.id,
            site_name=site.name,
            timezone=site.timezone,
            resource_id=resource.id,
            resource_name=resource.name,
            resource_kind=resource.kind,
            window_code=duty.window_code,
            starts_at=duty.starts_at,
            ends_at=duty.ends_at,
            paid_minutes=duty.paid_minutes,
            status=duty.status,
            required_headcount=duty.required_headcount,
        )
    return out


async def seat_views(
    uow: ShiftsUnitOfWork,
    pairs: list[tuple[m.Seat, m.Duty]],
    *,
    viewer_employee_id: UUID | None = None,
    hide_others: bool = False,
    warnings: dict[UUID, list[str]] | None = None,
) -> list[SeatView]:
    """hide_others: guard видит сотрудников только своих мест и мест того же наряда."""
    duties = await duty_views(uow, [duty for _, duty in pairs])
    own_duties = {duty.id for seat, duty in pairs if seat.current_employee_id == viewer_employee_id}
    replaced = await uow.versions.seats_with_prior_employee({seat.id for seat, _ in pairs})
    out: list[SeatView] = []
    for seat, duty in pairs:
        version = await uow.versions.get_by_id(seat.current_version_id)
        assert version is not None  # noqa: S101  # инвариант I2: current_version_id всегда существует
        hide = hide_others and seat.current_employee_id != viewer_employee_id and duty.id not in own_duties
        out.append(
            SeatView(
                seat_id=seat.id,
                duty=duties[duty.id],
                position=seat.position,
                version=version_view(version, hide_employee=hide),
                warnings=list((warnings or {}).get(seat.id, [])),
                replacement=seat.id in replaced and seat.current_employee_id is None,
            )
        )
    return out
