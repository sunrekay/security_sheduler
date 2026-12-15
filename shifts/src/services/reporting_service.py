"""Сводки владельца: считаются запросами по версиям, невыходам, поискам. docs/shifts/reporting.md."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from io import BytesIO
from typing import Any
from uuid import UUID

from openpyxl import Workbook

from src.constants import REPORT_MAX_RANGE_DAYS
from src.db import enums as e
from src.db.uow import ShiftsUnitOfWork
from src.exceptions import DomainValidationError, ForbiddenError
from src.services.common import Actor, commanded_resource_ids
from src.services.schedule import night_minutes, zone
from src.services.seat_engine import period_end_for, period_months, period_start_for
from src.shift_time import prorated_paid_minutes

LEAD_BUCKETS = (("under_2h", 0, 120), ("2h_12h", 120, 720), ("over_12h", 720, None))


@dataclass(frozen=True)
class Range:
    """Полуинтервал [start, end) в UTC."""

    start: datetime
    end: datetime


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, round(q * (len(ordered) - 1)))
    return ordered[index]


class ReportingService:
    """Разрез — организация; командир видит только ресурсы своих команд."""

    async def _range(self, uow: ShiftsUnitOfWork, actor: Actor, start: date, end: date) -> tuple[Range, Any]:
        if end < start:
            raise DomainValidationError("to раньше from")
        if (end - start).days >= REPORT_MAX_RANGE_DAYS:
            raise DomainValidationError(f"интервал больше {REPORT_MAX_RANGE_DAYS} дней")
        organization = await uow.organizations.get_by_id(actor.organization_id)
        tz = zone(organization.timezone if organization else "UTC")
        rng = Range(
            datetime.combine(start, time(0, 0), tzinfo=tz),
            datetime.combine(end + timedelta(days=1), time(0, 0), tzinfo=tz),
        )
        return rng, tz

    async def _resource_filter(
        self, uow: ShiftsUnitOfWork, actor: Actor, *, team_id: UUID | None, site_id: UUID | None
    ) -> list[UUID] | None:
        if actor.role is e.EmployeeRole.GUARD:
            raise ForbiddenError("сводки доступны командиру, администратору и владельцу")
        scope = await commanded_resource_ids(uow, actor)
        if team_id is None and site_id is None and scope is None:
            return None
        resources = await uow.resources.list_by_org(actor.organization_id, site_id=site_id)
        ids = [r.id for r in resources if team_id is None or r.team_id == team_id]
        return [rid for rid in ids if scope is None or rid in scope]

    async def staffing(
        self, uow: ShiftsUnitOfWork, actor: Actor, *, start: date, end: date, team_id: UUID | None, site_id: UUID | None
    ) -> list[dict[str, Any]]:
        rng, tz = await self._range(uow, actor, start, end)
        resource_ids = await self._resource_filter(uow, actor, team_id=team_id, site_id=site_id)
        pairs = await uow.seats.seats_with_duties(
            actor.organization_id, start=rng.start, end=rng.end, resource_ids=resource_ids
        )
        resources = {r.id: r for r in await uow.resources.list_by_org(actor.organization_id)}
        sites = {s.id: s for s in await uow.sites.list_by_org(actor.organization_id)}
        rows: dict[tuple[date, UUID], dict[str, Any]] = {}
        for seat, duty in pairs:
            key = (duty.starts_at.astimezone(tz).date(), duty.resource_id)
            row = rows.setdefault(
                key,
                {
                    "date": key[0].isoformat(),
                    "resource_id": str(duty.resource_id),
                    "site_name": sites[resources[duty.resource_id].site_id].name,  # ADR 0016: имена рядом с id
                    "resource_name": resources[duty.resource_id].name,
                    "total": 0,
                    "staffed": 0,
                    "open": 0,
                    "completed": 0,
                    "no_show": 0,
                    "replaced": 0,
                },
            )
            row["total"] += 1
            status = seat.current_status
            if status in (e.SeatStatus.PLANNED, e.SeatStatus.CONFIRMED):
                row["staffed"] += 1
            elif status in (e.SeatStatus.OPEN, e.SeatStatus.SEARCHING, e.SeatStatus.ESCALATED):
                row["open"] += 1
            elif status is e.SeatStatus.COMPLETED:
                row["completed"] += 1
            elif status is e.SeatStatus.NO_SHOW:
                row["no_show"] += 1
            history = await uow.versions.history(seat.id)
            if (
                history[0].employee_id is not None
                and history[0].employee_id != seat.current_employee_id
                and any(v.status is e.SeatStatus.OPEN for v in history)
                and seat.current_employee_id is not None
                and status is not e.SeatStatus.NO_SHOW
            ):
                row["replaced"] += 1
        return [rows[k] for k in sorted(rows, key=lambda k: (k[0], str(k[1])))]

    async def absences(self, uow: ShiftsUnitOfWork, actor: Actor, *, start: date, end: date) -> list[dict[str, Any]]:
        rng, _ = await self._range(uow, actor, start, end)
        if actor.role is e.EmployeeRole.GUARD:
            raise ForbiddenError("сводки доступны командиру, администратору и владельцу")
        scope = await commanded_resource_ids(uow, actor)
        rows: dict[UUID, dict[str, Any]] = {}
        for absence in await uow.absences.in_range(actor.organization_id, rng.start, rng.end):
            if scope is not None:
                pair = await uow.seats.with_duty(absence.seat_id)
                if pair is None or pair[1].resource_id not in scope:
                    continue
            row = rows.setdefault(
                absence.employee_id,
                {
                    "employee_id": str(absence.employee_id),
                    "absences": 0,
                    "under_2h": 0,
                    "2h_12h": 0,
                    "over_12h": 0,
                    "reasons": {},
                    "no_show": 0,
                },
            )
            row["absences"] += 1
            for name, low, high in LEAD_BUCKETS:
                if absence.lead_minutes >= low and (high is None or absence.lead_minutes < high):
                    row[name] += 1
            row["reasons"][absence.reason_code.value] = row["reasons"].get(absence.reason_code.value, 0) + 1
        pairs = await uow.seats.seats_with_duties(
            actor.organization_id,
            start=rng.start,
            end=rng.end,
            statuses=(e.SeatStatus.NO_SHOW,),
            resource_ids=list(scope) if scope is not None else None,
        )
        for seat, _ in pairs:
            assert seat.current_employee_id is not None  # noqa: S101  # no_show хранит сотрудника версии
            row = rows.setdefault(
                seat.current_employee_id,
                {
                    "employee_id": str(seat.current_employee_id),
                    "absences": 0,
                    "under_2h": 0,
                    "2h_12h": 0,
                    "over_12h": 0,
                    "reasons": {},
                    "no_show": 0,
                },
            )
            row["no_show"] += 1
        names = await uow.employees.names_of(set(rows))
        for employee_id, row in rows.items():
            row["employee_name"] = names.get(employee_id)
        return sorted(rows.values(), key=lambda r: (-r["absences"], r["employee_id"]))

    async def searches(self, uow: ShiftsUnitOfWork, actor: Actor, *, start: date, end: date) -> dict[str, Any]:
        rng, _ = await self._range(uow, actor, start, end)
        if actor.role is e.EmployeeRole.GUARD:
            raise ForbiddenError("сводки доступны командиру, администратору и владельцу")
        searches = await uow.searches.opened_in_range(actor.organization_id, rng.start, rng.end)
        reasons: dict[str, int] = {}
        fill_times: list[float] = []
        urgent_times: list[float] = []
        for search in searches:
            if search.state is e.SearchState.ACTIVE:
                continue  # ещё идёт: причины и времени закрытия нет
            assert search.close_reason is not None and search.closed_at is not None  # noqa: S101  # закрыт ⇒ есть оба
            reasons[search.close_reason.value] = reasons.get(search.close_reason.value, 0) + 1
            if search.state is e.SearchState.FILLED:
                seconds = (search.closed_at - search.opened_at).total_seconds()
                (urgent_times if search.urgent else fill_times).append(seconds)
        return {
            "total": len(searches),
            "close_reasons": reasons,
            "median_fill_seconds": _percentile(fill_times, 0.5),
            "p90_fill_seconds": _percentile(fill_times, 0.9),
            "urgent_median_fill_seconds": _percentile(urgent_times, 0.5),
            "calls": 0,
            "cost_kopecks": 0,
        }

    async def hours(self, uow: ShiftsUnitOfWork, actor: Actor, *, period_date: date) -> list[dict[str, Any]]:
        if actor.role is e.EmployeeRole.GUARD:
            raise ForbiddenError("сводки доступны командиру, администратору и владельцу")
        policy = await uow.labor_policies.get_by_id(actor.organization_id)
        period = policy.accounting_period if policy else e.AccountingPeriod.MONTH
        organization = await uow.organizations.get_by_id(actor.organization_id)
        tz = zone(organization.timezone if organization else "UTC")
        start = period_start_for(period_date, period)
        months = period_months(start, period)
        end = period_end_for(start, period)
        rng = Range(datetime.combine(start, time(0, 0), tzinfo=tz), datetime.combine(end, time(0, 0), tzinfo=tz))
        norm = await uow.calendar_norms.norm_minutes("RU", start.year, months)
        scope = await commanded_resource_ids(uow, actor)
        pairs = await uow.seats.seats_with_duties(
            actor.organization_id,
            start=rng.start,
            end=rng.end,
            statuses=(e.SeatStatus.PLANNED, e.SeatStatus.CONFIRMED, e.SeatStatus.COMPLETED),
            resource_ids=list(scope) if scope is not None else None,
        )
        rows: dict[UUID, dict[str, Any]] = {}
        sites = {s.id: s for s in await uow.sites.list_by_org(actor.organization_id)}
        resources = {r.id: r for r in await uow.resources.list_by_org(actor.organization_id)}
        for seat, duty in pairs:
            employee_id = seat.current_employee_id
            assert employee_id is not None  # noqa: S101  # planned/confirmed/completed ⇒ сотрудник есть
            version = await uow.versions.get_by_id(seat.current_version_id)
            assert version is not None  # noqa: S101  # инвариант I2
            row = rows.setdefault(
                employee_id,
                {
                    "employee_id": str(employee_id),
                    "shift_minutes": 0,
                    "paid_minutes": 0,
                    "night_minutes": 0,
                    "extra_shifts": 0,
                    "norm_minutes": norm,
                    "delta_minutes": 0,
                },
            )
            starts = max(duty.starts_at, version.effective_from or duty.starts_at)
            row["shift_minutes"] += int((duty.ends_at - starts).total_seconds() // 60)
            row["paid_minutes"] += prorated_paid_minutes(duty.starts_at, duty.ends_at, duty.paid_minutes, starts)
            site_tz = zone(sites[resources[duty.resource_id].site_id].timezone)
            row["night_minutes"] += night_minutes(starts, duty.ends_at, site_tz)
            if version.source in (e.VersionSource.BOOKING, e.VersionSource.OUTREACH, e.VersionSource.MANUAL):
                row["extra_shifts"] += 1
        names = await uow.employees.names_of(set(rows))
        for employee_id, row in rows.items():
            row["employee_name"] = names.get(employee_id)
            row["delta_minutes"] = row["paid_minutes"] - norm if norm is not None else None
        return sorted(rows.values(), key=lambda r: r["employee_id"])

    @staticmethod
    def hours_xlsx(rows: list[dict[str, Any]]) -> bytes:
        workbook = Workbook()
        sheet = workbook.active
        assert sheet is not None  # noqa: S101  # новая книга всегда содержит активный лист
        sheet.title = "Часы"
        headers = [
            "Сотрудник",
            "Оплачиваемые минуты",
            "Ночные минуты",
            "Выходы сверх графика",
            "Норма, минуты",
            "Разница, минуты",
            "На посту, минуты",
        ]
        sheet.append(headers)
        for row in rows:
            sheet.append(
                [
                    row.get("employee_name") or row["employee_id"],
                    row["paid_minutes"],
                    row["night_minutes"],
                    row["extra_shifts"],
                    row["norm_minutes"] if row["norm_minutes"] is not None else "Норма не задана",
                    row["delta_minutes"],
                    row["shift_minutes"],
                ]
            )
        buffer = BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
