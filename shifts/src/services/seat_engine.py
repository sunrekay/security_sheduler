"""Ядро мест: переходы версий, назначение под блокировками, оценка кандидата, нагрузка сотрудника."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from uuid import UUID, uuid4

from sched_services import utc_now
from sched_services.observability import MetricsRecorder
from src.db import dto, enums as e, models as m
from src.db.repositories import OCCUPIED, OPEN_STATUSES
from src.db.uow import ShiftsUnitOfWork
from src.exceptions import (
    DomainValidationError,
    NotEligibleError,
    NotFoundError,
    RuleBlockedError,
    SeatStateConflictError,
    SeatTakenError,
)
from src.services.common import Actor
from src.services.events import Aggregate, EventType
from src.services.labor_rules import CandidateContext, Evaluation, RulePolicy, Window, evaluate_rules
from src.services.notification_matrix import is_reachable
from src.services.notifications_service import NotificationService
from src.services.schedule import week_bounds, zone

NEIGHBOR_SPAN = timedelta(days=8)

ALLOWED_TRANSITIONS: dict[e.SeatStatus, frozenset[e.SeatStatus]] = {
    e.SeatStatus.PLANNED: frozenset(
        {
            e.SeatStatus.CONFIRMED,
            e.SeatStatus.OPEN,
            e.SeatStatus.COMPLETED,
            e.SeatStatus.NO_SHOW,
            e.SeatStatus.CANCELLED,
        }
    ),
    e.SeatStatus.CONFIRMED: frozenset(
        {e.SeatStatus.OPEN, e.SeatStatus.COMPLETED, e.SeatStatus.NO_SHOW, e.SeatStatus.CANCELLED}
    ),
    e.SeatStatus.OPEN: frozenset(
        {e.SeatStatus.SEARCHING, e.SeatStatus.PLANNED, e.SeatStatus.CONFIRMED, e.SeatStatus.CANCELLED}
    ),
    e.SeatStatus.SEARCHING: frozenset(
        {
            e.SeatStatus.OPEN,
            e.SeatStatus.PLANNED,
            e.SeatStatus.CONFIRMED,
            e.SeatStatus.ESCALATED,
            e.SeatStatus.CANCELLED,
        }
    ),
    e.SeatStatus.ESCALATED: frozenset(  # ADR 0021: повторный поиск из эскалации
        {e.SeatStatus.SEARCHING, e.SeatStatus.PLANNED, e.SeatStatus.CONFIRMED, e.SeatStatus.CANCELLED}
    ),
    e.SeatStatus.NO_SHOW: frozenset({e.SeatStatus.OPEN}),
    e.SeatStatus.COMPLETED: frozenset(),
    e.SeatStatus.CANCELLED: frozenset(),
}


def check_transition(current: e.SeatStatus, target: e.SeatStatus) -> None:
    if target not in ALLOWED_TRANSITIONS[current]:
        raise SeatStateConflictError(
            f"переход {current.value} → {target.value} не допускается", details={"current_status": current.value}
        )


def period_start_for(day: date, period: e.AccountingPeriod) -> date:
    if period is e.AccountingPeriod.YEAR:
        return date(day.year, 1, 1)
    if period is e.AccountingPeriod.QUARTER:
        return date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)
    return date(day.year, day.month, 1)


def period_months(start: date, period: e.AccountingPeriod) -> list[int]:
    length = {e.AccountingPeriod.MONTH: 1, e.AccountingPeriod.QUARTER: 3, e.AccountingPeriod.YEAR: 12}[period]
    return [((start.month - 1 + i) % 12) + 1 for i in range(length)]


class SeatEngine:
    """Единственная точка записи версий места; все переходы — через transition()."""

    def __init__(self, metrics: MetricsRecorder, notifications: NotificationService) -> None:
        self._metrics = metrics
        self._notifications = notifications

    async def create_first_version(
        self,
        uow: ShiftsUnitOfWork,
        *,
        duty: m.Duty,
        position: int,
        employee_id: UUID | None,
        status: e.SeatStatus,
        source: e.VersionSource,
        now: datetime,
    ) -> tuple[m.Seat, m.SeatVersion]:
        seat_id, version_id = uuid4(), uuid4()
        seat = await uow.seats.create(
            dto.CreateSeatDTO(
                id=seat_id,
                organization_id=duty.organization_id,
                duty_id=duty.id,
                position=position,
                current_version_id=version_id,
                current_status=status,
                current_employee_id=employee_id,
            )
        )
        version = await uow.versions.create(
            dto.CreateSeatVersionDTO(
                id=version_id,
                organization_id=duty.organization_id,
                seat_id=seat_id,
                version_no=1,
                status=status,
                source=source,
                employee_id=employee_id,
            )
        )
        self._metrics.inc("shifts_seat_transitions_total", {"from": "none", "to": status.value, "source": source.value})
        if employee_id is not None:
            await self.recompute_workload(uow, employee_id, now)
            await self._emit_assigned(uow, seat, version, employee_id)
        return seat, version

    async def transition(
        self,
        uow: ShiftsUnitOfWork,
        seat: m.Seat,
        *,
        status: e.SeatStatus,
        source: e.VersionSource,
        now: datetime,
        employee_id: UUID | None = None,
        actor_id: UUID | None = None,
        reason_code: e.ReasonCode | None = None,
        comment: str | None = None,
        rule_warnings: list[str] | None = None,
        search_id: UUID | None = None,
        offer_id: UUID | None = None,
        effective_from: datetime | None = None,
    ) -> m.SeatVersion:
        """Новая версия и материализация seats.current_* в одной транзакции."""
        current = await uow.versions.get_by_id(seat.current_version_id)
        if current is None:  # pragma: no cover  # FK current_version_id
            raise NotFoundError("seat_version")
        check_transition(seat.current_status, status)
        if status is e.SeatStatus.CANCELLED:
            employee_id = current.employee_id
        version = await uow.versions.create(
            dto.CreateSeatVersionDTO(
                id=uuid4(),
                organization_id=seat.organization_id,
                seat_id=seat.id,
                version_no=current.version_no + 1,
                status=status,
                source=source,
                employee_id=employee_id,
                actor_employee_id=actor_id,
                reason_code=reason_code,
                comment=comment,
                rule_warnings=list(rule_warnings or []),
                search_id=search_id,
                offer_id=offer_id,
                # остаток смены (I13): начало покрытия наследуется всеми последующими версиями места
                effective_from=effective_from if effective_from is not None else current.effective_from,
            )
        )
        previous_employee = seat.current_employee_id
        previous_status = seat.current_status
        seat.current_version_id = version.id
        seat.current_status = status
        seat.current_employee_id = None if status is e.SeatStatus.CANCELLED else employee_id
        await uow.session.flush()
        self._metrics.inc(
            "shifts_seat_transitions_total", {"from": previous_status.value, "to": status.value, "source": source.value}
        )
        for emp in {previous_employee, employee_id}:
            if emp is not None:
                await self.recompute_workload(uow, emp, now)
        if employee_id is not None and status in OCCUPIED and previous_status in OPEN_STATUSES:
            await self._emit_assigned(uow, seat, version, employee_id)
        return version

    async def _emit_assigned(
        self, uow: ShiftsUnitOfWork, seat: m.Seat, version: m.SeatVersion, employee_id: UUID
    ) -> None:
        await uow.outbox.add(
            EventType.SEAT_ASSIGNED,
            Aggregate.SEAT,
            seat.id,
            {"seat_id": str(seat.id), "seat_version_id": str(version.id), "employee_id": str(employee_id)},
            organization_id=seat.organization_id,
        )

    async def assign(
        self,
        uow: ShiftsUnitOfWork,
        *,
        seat_id: UUID,
        employee_id: UUID,
        source: e.VersionSource,
        actor: Actor | None,
        base_version_no: int,
        comment: str | None = None,
        offer_id: UUID | None = None,
        automatic: bool = False,
    ) -> m.SeatVersion:
        """Блокировки: сначала сотрудник, потом место. Проигравший в гонке получает SEAT_TAKEN."""
        now = utc_now()
        employee = await uow.employees.lock(employee_id)
        if employee is None or employee.organization_id != uow.organization_id:
            raise NotFoundError("employee")
        seat = await uow.seats.lock(seat_id)
        if seat is None:
            raise NotFoundError("seat")
        duty = await uow.duties.get_by_id(seat.duty_id)
        current = await uow.versions.get_by_id(seat.current_version_id)
        if duty is None or current is None:  # pragma: no cover  # FK
            raise NotFoundError("duty")
        if seat.current_status in OCCUPIED:
            raise SeatTakenError("место уже занято", details={"current_status": seat.current_status.value})
        if current.version_no != base_version_no or seat.current_status not in OPEN_STATUSES:
            raise SeatStateConflictError(
                "статус места не допускает назначение либо версия устарела",
                details={"current_status": seat.current_status.value, "current_version_no": current.version_no},
            )
        if duty.status is e.DutyStatus.CANCELLED or duty.ends_at <= now:
            raise SeatStateConflictError(
                "наряд отменён или завершён", details={"current_status": seat.current_status.value}
            )
        own_return = source in (e.VersionSource.BOOKING, e.VersionSource.MANUAL)  # ADR 0015: возврат сам или командиром
        evaluation = await self.evaluate(uow, employee, seat, duty, automatic=automatic, own_return=own_return)
        if evaluation.excluded_by:
            raise NotEligibleError("сотрудник не проходит фильтры", details={"filters": list(evaluation.excluded_by)})
        if evaluation.blocked_by:
            raise RuleBlockedError("назначение нарушает правило", details={"rules": list(evaluation.blocked_by)})
        if evaluation.warnings and source is e.VersionSource.MANUAL and not (comment or "").strip():
            raise DomainValidationError(
                "при предупреждениях правил обязателен comment", details={"rules": list(evaluation.warnings)}
            )
        settings = await uow.settings.get_by_id(seat.organization_id)
        assert settings is not None  # noqa: S101  # настройки создаются вместе с организацией
        lead = timedelta(hours=settings.confirmation_lead_hours)
        status = (
            e.SeatStatus.PLANNED
            if settings.confirmation_enabled and duty.starts_at - now > lead
            else e.SeatStatus.CONFIRMED
        )
        search = await uow.searches.active_for_seat(seat.id)
        version = await self.transition(
            uow,
            seat,
            status=status,
            source=source,
            now=now,
            employee_id=employee_id,
            actor_id=actor.employee_id if actor else None,
            comment=comment,
            rule_warnings=list(evaluation.warnings),
            search_id=search.id if search else None,
            offer_id=offer_id,
        )
        if search is not None:
            reasons = {e.VersionSource.BOOKING: e.CloseReason.BOOKED, e.VersionSource.OUTREACH: e.CloseReason.ACCEPTED}
            await self.close_search(
                uow,
                search,
                close_reason=reasons.get(source, e.CloseReason.MANUAL),
                filled_version_id=version.id,
                now=now,
            )
        return version

    async def close_search(
        self,
        uow: ShiftsUnitOfWork,
        search: m.Search,
        *,
        close_reason: e.CloseReason,
        now: datetime,
        filled_version_id: UUID | None = None,
    ) -> None:
        state = {
            e.CloseReason.CUTOFF: e.SearchState.ESCALATED,
            e.CloseReason.EXHAUSTED: e.SearchState.ESCALATED,
            e.CloseReason.STOPPED: e.SearchState.CANCELLED,
            e.CloseReason.CANCELLED: e.SearchState.CANCELLED,
        }.get(close_reason, e.SearchState.FILLED)
        await uow.searches.update(
            search.id,
            dto.UpdateSearchDTO(
                state=state, closed_at=now, close_reason=close_reason, filled_version_id=filled_version_id
            ),
        )
        self._metrics.inc(
            "shifts_searches_closed_total", {"close_reason": close_reason.value, "stage": search.stage.value}
        )
        if state is e.SearchState.FILLED:
            self._metrics.observe(
                "shifts_search_time_to_fill_seconds",
                (now - search.opened_at).total_seconds(),
                {"urgent": str(search.urgent).lower()},
            )
            await uow.outbox.add(
                EventType.SEARCH_FILLED,
                Aggregate.SEARCH,
                search.id,
                {"search_id": str(search.id), "filled_version_id": str(filled_version_id)},
                organization_id=search.organization_id,
            )
        elif state is e.SearchState.CANCELLED:
            await uow.outbox.add(
                EventType.SEARCH_CLOSED,
                Aggregate.SEARCH,
                search.id,
                {"search_id": str(search.id), "close_reason": close_reason.value},
                organization_id=search.organization_id,
            )

    async def evaluate(
        self,
        uow: ShiftsUnitOfWork,
        employee: m.Employee,
        seat: m.Seat,
        duty: m.Duty,
        *,
        automatic: bool,
        own_return: bool = False,
    ) -> Evaluation:
        """own_return: возврат на своё место после отказа (ADR 0015) — фильтр бывшего сотрудника не действует."""
        resource = await uow.resources.get_by_id(duty.resource_id)
        organization = await uow.organizations.get_by_id(seat.organization_id)
        assert resource is not None and organization is not None  # noqa: S101  # FK
        tz = zone(organization.timezone)
        clearance = await uow.clearances.active(employee.id, resource.site_id, duty.starts_at.astimezone(tz).date())
        windows = await uow.seats.occupied_windows(
            employee.id, duty.starts_at - NEIGHBOR_SPAN, duty.ends_at + NEIGHBOR_SPAN, exclude_seat_id=seat.id
        )
        history = await uow.versions.history(seat.id)
        previous_occupant = next(
            (
                v.employee_id
                for v in reversed(history)
                if v.employee_id is not None and v.status is not e.SeatStatus.CANCELLED
            ),
            None,
        )
        recipient = await self._notifications.recipient_for(uow, employee)
        workload = await uow.workloads.get_by_id(employee.id)
        week_start, week_end = week_bounds(duty.starts_at, tz)
        ctx = CandidateContext(
            status=employee.status,
            is_schedulable=employee.is_schedulable,
            has_clearance=clearance is not None,
            is_previous_occupant=previous_occupant == employee.id
            and seat.current_status in OPEN_STATUSES
            and not own_return,
            reachable=is_reachable(recipient, self._notifications.enabled),
            neighbors=tuple(Window(s, en) for _, s, en in windows),
            period_paid_minutes=workload.period_paid_minutes if workload else 0,
            period_norm_minutes=workload.period_norm_minutes if workload else 0,
            year_paid_minutes=workload.year_paid_minutes if workload else 0,
            year_norm_minutes=workload.year_norm_minutes if workload else 0,
            week_start=week_start,
            week_end=week_end,
        )
        policy_model = await uow.labor_policies.get_by_id(seat.organization_id)
        policy = RulePolicy.from_model(policy_model) if policy_model else RulePolicy()
        return evaluate_rules(policy, ctx, Window(duty.starts_at, duty.ends_at), automatic=automatic)

    async def open_future_seats(
        self,
        uow: ShiftsUnitOfWork,
        *,
        employee_id: UUID,
        reason_code: e.ReasonCode,
        actor_id: UUID | None,
        now: datetime,
        resource_ids: set[UUID] | None = None,
        day: date | None = None,
        except_window_code: str | None = None,
    ) -> list[tuple[m.Seat, m.Duty]]:
        """Открывает только будущие места сотрудника; прошедшие и чужие не меняются (I17).

        `day` сужает выборку до одной даты, `except_window_code` оставляет место этого окна нетронутым:
        правка дня меняет окно и снимает человека только со старой смены (ADR 0024).
        """
        opened: list[tuple[m.Seat, m.Duty]] = []
        for seat, duty in await uow.seats.future_of_employee(employee_id, now):
            if resource_ids is not None and duty.resource_id not in resource_ids:
                continue
            if day is not None and duty.duty_date != day:
                continue
            if except_window_code is not None and duty.window_code == except_window_code:
                continue
            locked = await uow.seats.lock(seat.id)
            assert locked is not None  # noqa: S101  # строка только что выбрана
            await self.transition(
                uow,
                locked,
                status=e.SeatStatus.OPEN,
                source=e.VersionSource.SYSTEM,
                now=now,
                actor_id=actor_id,
                reason_code=reason_code,
            )
            opened.append((locked, duty))
        return opened

    async def recompute_workload(self, uow: ShiftsUnitOfWork, employee_id: UUID, now: datetime) -> None:
        employee = await uow.employees.get_by_id(employee_id)
        if employee is None:
            return
        organization = await uow.organizations.get_by_id(employee.organization_id)
        policy = await uow.labor_policies.get_by_id(employee.organization_id)
        tz = zone(organization.timezone if organization else "UTC")
        period = policy.accounting_period if policy else e.AccountingPeriod.MONTH
        today = now.astimezone(tz).date()
        period_start = period_start_for(today, period)
        months = period_months(period_start, period)
        start_dt = datetime.combine(period_start, datetime.min.time(), tzinfo=tz)
        end_dt = start_dt + timedelta(days=31 * len(months) + 3)
        year_dt = datetime.combine(date(today.year, 1, 1), datetime.min.time(), tzinfo=tz)
        period_minutes, extra = await uow.versions.paid_minutes_for(employee_id, start_dt, end_dt)
        year_minutes, _ = await uow.versions.paid_minutes_for(employee_id, year_dt, year_dt + timedelta(days=366))
        period_norm = (
            await uow.calendar_norms.norm_minutes("RU", today.year, months) or 0
        )  # нет календаря — правило молчит
        year_norm = await uow.calendar_norms.norm_minutes("RU", today.year, list(range(1, 13))) or 0
        windows = await uow.seats.occupied_windows(employee_id, now - timedelta(days=60), now + timedelta(days=60))
        past = [en for _, _, en in windows if en <= now]
        future = [s for _, s, _ in windows if s > now]
        values = {
            "period_start": period_start,
            "last_shift_end_at": max(past) if past else None,
            "next_shift_start_at": min(future) if future else None,
            "period_paid_minutes": period_minutes,
            "period_norm_minutes": period_norm,
            "year_paid_minutes": year_minutes,
            "year_norm_minutes": year_norm,
            "extra_shifts_in_period": extra,
        }
        if await uow.workloads.get_by_id(employee_id) is None:
            await uow.workloads.create(
                dto.CreateEmployeeWorkloadDTO(
                    employee_id=employee_id, organization_id=employee.organization_id, **values
                )
            )
        else:
            await uow.workloads.update(employee_id, dto.UpdateEmployeeWorkloadDTO(**values))
