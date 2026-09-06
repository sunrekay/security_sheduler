"""Представления для API: место с нарядом и версией. Сборка пачками, без N+1."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time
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
class WindowCatalogView:
    """Окно ресурса в каталоге организации: конструктор графика показывает код с временем (ADR 0024)."""

    window_id: UUID
    resource_id: UUID
    resource_name: str
    site_name: str
    code: str
    starts_local: time
    duration_minutes: int
    paid_minutes: int


@dataclass(frozen=True)
class PlanDayView:
    """День плана назначения: что стоит по циклу или по правке и что из этого уже стало нарядом."""

    day: date
    window_code: str | None
    source: str  # cycle — из цикла шаблона, exception — точечная правка дня
    starts_at: datetime | None
    ends_at: datetime | None
    duty_id: UUID | None
    seat_id: UUID | None
    seat_status: e.SeatStatus | None
    comment: str | None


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
    employee_name: str | None = None  # ADR 0016: имя рядом с идентификатором; None — сотрудник скрыт или его нет
    actor_name: str | None = None


@dataclass(frozen=True)
class AbsenceView:
    reason_code: e.ReasonCode
    comment: str | None
    reported_at: datetime


@dataclass(frozen=True)
class SeatView:
    seat_id: UUID
    duty: DutyView
    position: int
    version: VersionView
    warnings: list[str] = field(default_factory=list)
    replacement: bool = False  # место уже кем-то занималось: внеплановая смена (отказ, невыход), не дыра графика
    absence: AbsenceView | None = None  # ADR 0015: свой отказ, пока место свободно; только в «своих местах»
    replaced_employee_name: str | None = None  # кого заменяют: последний сотрудник места, отличный от текущего


@dataclass(frozen=True)
class SearchView:
    """Поиск со сводкой места: командир видит, что за смена и кого заменяют, без запроса на строку (ADR 0017)."""

    search_id: UUID
    seat_id: UUID
    state: e.SearchState
    stage: e.SearchStage
    urgent: bool
    opened_at: datetime
    cutoff_at: datetime
    closed_at: datetime | None
    close_reason: e.CloseReason | None
    site_name: str
    resource_name: str
    window_code: str
    starts_at: datetime
    ends_at: datetime
    timezone: str
    replaced_employee_name: str | None  # последний сотрудник места; None — пост не был закрыт графиком
    candidates_total: int
    assigned_employee_id: UUID | None = (
        None  # ADR 0018: текущий сотрудник места — у закрытого поиска тот, кто взял смену
    )
    assigned_employee_name: str | None = None
    candidates_eligible: int = 0  # ADR 0020: ранг есть, предупреждений нет
    candidates_warned: int = 0  # ранг есть, есть предупреждения
    candidates_excluded: int = 0  # ранга нет
    iteration: int = 1  # порядковый номер поиска по этому месту
    seat_status: e.SeatStatus | None = None  # текущий статус места
    current_search_id: UUID | None = None  # активный поиск по месту, если это другой поиск


@dataclass(frozen=True)
class SearchDetailView:
    search: SearchView
    candidates: list[m.SearchCandidate]
    offers: list[m.Offer]
    names: dict[UUID, str]  # ADR 0016: имена кандидатов и адресатов предложений


async def search_views(uow: ShiftsUnitOfWork, searches: list[m.Search]) -> list[SearchView]:
    """Сводка места, имя заменяемого и число кандидатов — пачками, без N+1."""
    seat_ids = {s.seat_id for s in searches}
    pairs = await uow.seats.with_duties_by_ids(seat_ids)
    duties = await duty_views(uow, [duty for _, duty in pairs.values()])
    last = await uow.versions.last_employee_of(seat_ids)
    current = {seat_id: seat.current_employee_id for seat_id, (seat, _) in pairs.items()}
    names = await uow.employees.names_of(set(last.values()) | {eid for eid in current.values() if eid})
    replaced = {seat_id: names.get(employee_id) for seat_id, employee_id in last.items()}
    counts = await uow.candidates.count_by_search({s.id for s in searches})
    iterations = await uow.searches.iterations(seat_ids)
    active = await uow.searches.active_for_seats(seat_ids)
    out: list[SearchView] = []
    for s in searches:
        seat, duty_model = pairs[s.seat_id]  # FK: место и наряд есть всегда
        duty = duties[duty_model.id]
        assigned = current[s.seat_id]
        eligible, warned, excluded = counts.get(s.id, (0, 0, 0))
        other = active.get(s.seat_id)
        out.append(
            SearchView(
                search_id=s.id,
                seat_id=s.seat_id,
                state=s.state,
                stage=s.stage,
                urgent=s.urgent,
                opened_at=s.opened_at,
                cutoff_at=s.cutoff_at,
                closed_at=s.closed_at,
                close_reason=s.close_reason,
                site_name=duty.site_name,
                resource_name=duty.resource_name,
                window_code=duty.window_code,
                starts_at=duty.starts_at,
                ends_at=duty.ends_at,
                timezone=duty.timezone,
                replaced_employee_name=replaced.get(s.seat_id),
                candidates_total=eligible + warned + excluded,
                assigned_employee_id=assigned,
                assigned_employee_name=names.get(assigned) if assigned is not None else None,
                candidates_eligible=eligible,
                candidates_warned=warned,
                candidates_excluded=excluded,
                iteration=iterations.get(s.id, 1),
                seat_status=seat.current_status,
                current_search_id=other if other != s.id else None,
            )
        )
    return out


def _ids(versions: list[m.SeatVersion]) -> set[UUID]:
    return {v.employee_id for v in versions if v.employee_id} | {
        v.actor_employee_id for v in versions if v.actor_employee_id
    }


def version_view(
    version: m.SeatVersion, *, hide_employee: bool = False, names: Mapping[UUID, str] | None = None
) -> VersionView:
    lookup = names or {}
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
        employee_name=None if hide_employee or version.employee_id is None else lookup.get(version.employee_id),
        actor_name=None
        if hide_employee or version.actor_employee_id is None
        else lookup.get(version.actor_employee_id),
    )


async def version_views(uow: ShiftsUnitOfWork, versions: list[m.SeatVersion]) -> list[VersionView]:
    """История места с именами одной выборкой (ADR 0016); скрытие для охранника решает сервис до вызова."""
    names = await uow.employees.names_of(_ids(versions))
    return [version_view(v, names=names) for v in versions]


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
    absences: dict[UUID, m.Absence] | None = None,
) -> list[SeatView]:
    """hide_others: guard видит сотрудников только своих мест и мест того же наряда; absences — отказы зрителя."""
    duties = await duty_views(uow, [duty for _, duty in pairs])
    own_duties = {duty.id for seat, duty in pairs if seat.current_employee_id == viewer_employee_id}
    replaced = await uow.versions.seats_with_prior_employee({seat.id for seat, _ in pairs})
    versions: dict[UUID, m.SeatVersion] = {}
    for seat, _ in pairs:
        version = await uow.versions.get_by_id(seat.current_version_id)
        assert version is not None  # noqa: S101  # инвариант I2: current_version_id всегда существует
        versions[seat.id] = version
    prior = await uow.versions.prior_employee_of({seat.id for seat, _ in pairs})
    names = await uow.employees.names_of(_ids(list(versions.values())) | set(prior.values()))
    out: list[SeatView] = []
    for seat, duty in pairs:
        version = versions[seat.id]
        hide = hide_others and seat.current_employee_id != viewer_employee_id and duty.id not in own_duties
        absence = (absences or {}).get(seat.id)
        out.append(
            SeatView(
                seat_id=seat.id,
                duty=duties[duty.id],
                position=seat.position,
                version=version_view(version, hide_employee=hide, names=names),
                warnings=list((warnings or {}).get(seat.id, [])),
                replacement=seat.id in replaced and seat.current_employee_id is None,
                absence=AbsenceView(absence.reason_code, absence.comment, absence.reported_at) if absence else None,
                replaced_employee_name=None if hide else names.get(prior.get(seat.id, seat.id)),
            )
        )
    return out
