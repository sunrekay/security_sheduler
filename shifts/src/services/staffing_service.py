"""Объекты, ресурсы, окна, допуски, шаблоны, генерация нарядов и операции с местом. docs/shifts/staffing.md."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime, timedelta
from typing import Any
from uuid import UUID

from sched_services import utc_now
from sched_services.observability import MetricsRecorder
from src.constants import REMAINDER_REPLACEMENT_MIN_MINUTES
from src.db import dto, enums as e, models as m
from src.db.repositories import OCCUPIED, OPEN_STATUSES
from src.db.uow import ShiftsUnitOfWork
from src.exceptions import (
    DomainValidationError,
    ForbiddenError,
    NotEligibleError,
    NotFoundError,
    RuleBlockedError,
    SeatStateConflictError,
)
from src.services.common import (
    Actor,
    commanded_resource_ids,
    require_admin,
    require_seat_scope,
    subordinate_ids,
    unique_guard,
)
from src.services.notifications_service import NotificationService
from src.services.outreach_service import OutreachService
from src.services.schedule import OFF_DAY, day_token, validate_cycle, window_bounds, zone
from src.services.seat_engine import SeatEngine, period_months, period_start_for
from src.services.views import PlanDayView, SeatView, WindowCatalogView, seat_views

ABSENCE_REASONS = (e.ReasonCode.SICK, e.ReasonCode.FAMILY, e.ReasonCode.TRANSPORT, e.ReasonCode.OTHER)
SUMMARY_WINDOW = timedelta(days=90)  # ADR 0022: отказы и неявки в сводке сотрудника
LATE_ABSENCE_MINUTES = 120  # отказ меньше чем за два часа до смены
ACTION_WINDOW = timedelta(hours=48)  # неподтверждённые смены, которые уже пора трогать
MAX_PLAN_DAYS = 92  # ADR 0024: горизонт плана назначения за один запрос


@dataclass(frozen=True)
class ExceptionApplied:
    """Результат правки дня графика: что записано и что из этого сразу изменилось в нарядах (ADR 0024)."""

    day: date
    window_code: str | None
    duties_created: int
    seats_created: int
    released_seats: int


@dataclass(frozen=True)
class ClearanceGrant:
    """Результат выдачи допуска: сама запись и число мест, возвращённых сотруднику (ADR 0019)."""

    clearance: m.Clearance
    restored_seats: int


@dataclass(frozen=True)
class NextConfirmation:
    """Ближайшая неподтверждённая смена сотрудника и срок ответа."""

    seat_id: UUID
    starts_at: datetime
    due_at: datetime


@dataclass(frozen=True)
class EmployeeSummary:
    """Сводка сотрудника для карточки подчинённого (ADR 0022): нагрузка, отказы, ближайшее подтверждение, проблемы."""

    employee_id: UUID
    period_start: date
    period_end: date
    paid_minutes: int
    norm_minutes: int | None
    load_percent: int | None
    extra_shifts: int
    absences: int
    absences_under_2h: int
    no_shows: int
    last_absence_at: datetime | None
    next_confirmation: NextConfirmation | None
    declined_open: int
    unconfirmed_soon: int


@dataclass(frozen=True)
class AssignableView:
    """Кандидат на ручное назначение с результатом правил для конкретного места (ADR 0022)."""

    employee_id: UUID
    full_name: str
    eligible: bool
    excluded_by: list[str]
    warnings: list[str]
    rest_before_minutes: int | None


@dataclass
class GenerationReport:
    """Итог одного прогона генерации."""

    duties_created: int = 0
    seats_created: int = 0
    conflicts: list[tuple[UUID, date]] = field(default_factory=list)


class StaffingService:
    """Оркестрирует SeatEngine и OutreachService; сам не пишет версии напрямую."""

    def __init__(
        self,
        metrics: MetricsRecorder,
        engine: SeatEngine,
        outreach: OutreachService,
        notifications: NotificationService,
    ) -> None:
        self._metrics = metrics
        self._engine = engine
        self._outreach = outreach
        self._notifications = notifications

    # ------------------------------------------------------------ справочники

    async def _audit(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        *,
        entity: e.AuditEntity,
        entity_id: UUID,
        action: str,
        diff: dict[str, Any],
    ) -> None:
        await uow.audit.create(
            dto.CreateAuditRecordDTO(
                organization_id=actor.organization_id,
                entity=entity,
                entity_id=entity_id,
                action=action,
                diff=diff,
                actor_employee_id=actor.employee_id,
            )
        )

    async def create_site(
        self, uow: ShiftsUnitOfWork, actor: Actor, *, name: str, address: str | None, timezone: str | None
    ) -> m.Site:
        require_admin(actor)
        organization = await uow.organizations.get_by_id(actor.organization_id)
        assert organization is not None  # noqa: S101  # актор принадлежит организации
        tz_name = timezone or organization.timezone
        zone(tz_name)
        async with unique_guard(uow, "name", "объект с таким именем есть"):
            site = await uow.sites.create(
                dto.CreateSiteDTO(organization_id=actor.organization_id, name=name, address=address, timezone=tz_name)
            )
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.SITE,
            entity_id=site.id,
            action="create",
            diff={"name": {"from": None, "to": name}},
        )
        return site

    async def update_site(self, uow: ShiftsUnitOfWork, actor: Actor, site_id: UUID, patch: dto.UpdateSiteDTO) -> m.Site:
        require_admin(actor)
        site = await uow.sites.get_by_id(site_id)
        if site is None:
            raise NotFoundError("site")
        if patch.timezone:
            zone(patch.timezone)
        before = {k: getattr(site, k) for k in patch.model_dump(exclude_unset=True)}
        async with unique_guard(uow, "name", "объект с таким именем есть"):
            updated = await uow.sites.update(site_id, patch)
        assert updated is not None  # noqa: S101  # найден выше
        diff = {k: {"from": str(v), "to": str(getattr(updated, k))} for k, v in before.items()}
        await self._audit(uow, actor, entity=e.AuditEntity.SITE, entity_id=site_id, action="update", diff=diff)
        return updated

    async def list_sites(self, uow: ShiftsUnitOfWork, actor: Actor) -> list[m.Site]:
        return await uow.sites.list_by_org(actor.organization_id)

    async def create_resource(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        *,
        site_id: UUID,
        kind: e.ResourceKind,
        name: str,
        headcount: int,
        team_id: UUID | None,
    ) -> m.Resource:
        require_admin(actor)
        if await uow.sites.get_by_id(site_id) is None:
            raise NotFoundError("site")
        if team_id is not None and await uow.teams.get_by_id(team_id) is None:
            raise NotFoundError("team")
        async with unique_guard(uow, "name", "ресурс с таким именем есть на объекте"):
            resource = await uow.resources.create(
                dto.CreateResourceDTO(
                    organization_id=actor.organization_id,
                    site_id=site_id,
                    kind=kind,
                    name=name,
                    headcount=headcount,
                    team_id=team_id,
                )
            )
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.RESOURCE,
            entity_id=resource.id,
            action="create",
            diff={"name": {"from": None, "to": name}},
        )
        return resource

    async def update_resource(
        self, uow: ShiftsUnitOfWork, actor: Actor, resource_id: UUID, patch: dto.UpdateResourceDTO
    ) -> m.Resource:
        require_admin(actor)
        resource = await uow.resources.get_by_id(resource_id)
        if resource is None:
            raise NotFoundError("resource")
        if patch.team_id is not None and await uow.teams.get_by_id(patch.team_id) is None:
            raise NotFoundError("team")
        async with unique_guard(uow, "name", "ресурс с таким именем есть на объекте"):
            updated = await uow.resources.update(resource_id, patch)
        assert updated is not None  # noqa: S101  # найден выше
        diff = {k: {"to": str(v)} for k, v in patch.model_dump(exclude_unset=True).items()}
        await self._audit(uow, actor, entity=e.AuditEntity.RESOURCE, entity_id=resource_id, action="update", diff=diff)
        return updated

    async def list_resources(self, uow: ShiftsUnitOfWork, actor: Actor, *, site_id: UUID | None) -> list[m.Resource]:
        return await uow.resources.list_by_org(actor.organization_id, site_id=site_id)

    async def set_windows(
        self, uow: ShiftsUnitOfWork, actor: Actor, resource_id: UUID, windows: list[dto.CreateShiftWindowDTO]
    ) -> list[m.ShiftWindow]:
        """PUT семантика: активные окна ресурса заменяются набором; коды уникальны."""
        require_admin(actor)
        resource = await uow.resources.get_by_id(resource_id)
        if resource is None:
            raise NotFoundError("resource")
        codes = [w.code for w in windows]
        if len(set(codes)) != len(codes):
            raise DomainValidationError("коды окон повторяются")
        for old in await uow.windows.active_for(resource_id):
            await uow.windows.update(old.id, dto.UpdateShiftWindowDTO(is_active=False))
        created: list[m.ShiftWindow] = []
        for window in windows:
            if window.paid_minutes > window.duration_minutes:
                raise DomainValidationError("paid_minutes не больше duration_minutes")
            existing = await uow.windows.find_one(resource_id=resource_id, code=window.code)
            if existing is not None:
                updated = await uow.windows.update(
                    existing.id,
                    dto.UpdateShiftWindowDTO(
                        starts_local=window.starts_local,
                        duration_minutes=window.duration_minutes,
                        paid_minutes=window.paid_minutes,
                        is_active=True,
                    ),
                )
                assert updated is not None  # noqa: S101  # найден выше
                created.append(updated)
            else:
                created.append(await uow.windows.create(window))
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.SHIFT_WINDOW,
            entity_id=resource_id,
            action="update",
            diff={"codes": {"to": codes}},
        )
        return created

    async def grant_clearance(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        *,
        employee_id: UUID,
        site_id: UUID,
        granted_at: date,
        expires_at: date | None,
    ) -> ClearanceGrant:
        """Выдача допуска; повторная выдача возвращает сотрудника на места, открытые отзывом (ADR 0019)."""
        require_admin(actor)
        employee = await uow.employees.get_in_org(actor.organization_id, employee_id)
        if employee is None:
            raise NotFoundError("employee")
        if employee.status is e.EmployeeStatus.DISMISSED:  # ADR 0023: увольнение снимает допуски и закрывает выдачу
            raise DomainValidationError("уволенному сотруднику допуск не выдаётся")
        if await uow.sites.get_by_id(site_id) is None:
            raise NotFoundError("site")
        if expires_at is not None and expires_at < granted_at:
            raise DomainValidationError("expires_at раньше granted_at")
        async with unique_guard(uow, "clearance", "действующий допуск уже есть"):
            clearance = await uow.clearances.create(
                dto.CreateClearanceDTO(
                    organization_id=actor.organization_id,
                    employee_id=employee_id,
                    site_id=site_id,
                    granted_at=granted_at,
                    expires_at=expires_at,
                    created_by=actor.employee_id,
                )
            )
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.CLEARANCE,
            entity_id=clearance.id,
            action="create",
            diff={"site_id": {"to": str(site_id)}},
        )
        restored = await self._restore_after_grant(uow, actor, employee_id=employee_id, site_id=site_id)
        return ClearanceGrant(clearance, restored)

    async def _restore_after_grant(
        self, uow: ShiftsUnitOfWork, actor: Actor, *, employee_id: UUID, site_id: UUID
    ) -> int:
        """Будущие свободные места объекта, открытые именно отзывом допуска у этого сотрудника, возвращаются ему.

        Возврат — обычное назначение с проверками правил; конфликт оставляет место открытым, им займётся командир.
        """
        now = utc_now()
        pairs = await uow.seats.vacant_future_on_site(site_id, now)
        last = await uow.versions.last_employee_of({seat.id for seat, _ in pairs})
        restored = 0
        for seat, _duty in pairs:
            if last.get(seat.id) != employee_id:
                continue
            history = await uow.versions.history(seat.id)
            mine = max(i for i, v in enumerate(history) if v.employee_id == employee_id)
            if history[mine + 1].reason_code is not e.ReasonCode.CLEARANCE_REVOKED:
                continue  # открылось отказом, невыходом или сменой статуса — не возвращаем
            try:
                await self._engine.assign(
                    uow,
                    seat_id=seat.id,
                    employee_id=employee_id,
                    source=e.VersionSource.MANUAL,
                    actor=actor,
                    base_version_no=history[-1].version_no,
                    comment="допуск возвращён",
                )
            except (NotEligibleError, RuleBlockedError, SeatStateConflictError):
                continue  # пересечение или правило: место остаётся открытым
            restored += 1
        return restored

    async def revoke_clearance(self, uow: ShiftsUnitOfWork, actor: Actor, *, employee_id: UUID, site_id: UUID) -> None:
        """Отзыв допуска открывает будущие места сотрудника на ресурсах объекта в той же транзакции."""
        require_admin(actor)
        now = utc_now()
        active = [c for c in await uow.clearances.active_for_employee(employee_id) if c.site_id == site_id]
        if not active:
            raise NotFoundError("clearance")
        for clearance in active:
            await uow.clearances.update(clearance.id, dto.UpdateClearanceDTO(revoked_at=now))
        resource_ids = set(await uow.resources.by_site_for_employee_seats(site_id))
        opened = await self._engine.open_future_seats(
            uow,
            employee_id=employee_id,
            reason_code=e.ReasonCode.CLEARANCE_REVOKED,
            actor_id=actor.employee_id,
            now=now,
            resource_ids=resource_ids,
        )
        await self._start_searches(uow, opened, now)
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.CLEARANCE,
            entity_id=active[0].id,
            action="delete",
            diff={"site_id": {"from": str(site_id)}},
        )

    async def create_template(
        self, uow: ShiftsUnitOfWork, actor: Actor, *, name: str, cycle: list[str]
    ) -> m.ScheduleTemplate:
        require_admin(actor)
        validate_cycle(cycle)
        async with unique_guard(uow, "name", "шаблон с таким именем есть"):
            template = await uow.templates.create(
                dto.CreateScheduleTemplateDTO(organization_id=actor.organization_id, name=name, cycle=cycle)
            )
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.SCHEDULE_TEMPLATE,
            entity_id=template.id,
            action="create",
            diff={"cycle": {"to": cycle}},
        )
        return template

    async def update_template(
        self, uow: ShiftsUnitOfWork, actor: Actor, template_id: UUID, patch: dto.UpdateScheduleTemplateDTO
    ) -> m.ScheduleTemplate:
        require_admin(actor)
        if await uow.templates.get_by_id(template_id) is None:
            raise NotFoundError("template")
        if patch.cycle is not None:
            validate_cycle(patch.cycle)
        async with unique_guard(uow, "name", "шаблон с таким именем есть"):
            updated = await uow.templates.update(template_id, patch)
        assert updated is not None  # noqa: S101  # найден выше
        diff = {k: {"to": str(v)} for k, v in patch.model_dump(exclude_unset=True).items()}
        await self._audit(
            uow, actor, entity=e.AuditEntity.SCHEDULE_TEMPLATE, entity_id=template_id, action="update", diff=diff
        )
        return updated

    async def list_templates(self, uow: ShiftsUnitOfWork, actor: Actor) -> list[m.ScheduleTemplate]:
        return await uow.templates.list_by_org(actor.organization_id)

    async def create_assignment(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        *,
        employee_id: UUID,
        template_id: UUID,
        resource_id: UUID,
        anchor_date: date,
        valid_from: date,
        valid_to: date | None,
    ) -> m.ScheduleAssignment:
        require_admin(actor)
        if await uow.employees.get_in_org(actor.organization_id, employee_id) is None:
            raise NotFoundError("employee")
        template = await uow.templates.get_by_id(template_id)
        if template is None:
            raise NotFoundError("template")
        resource = await uow.resources.get_by_id(resource_id)
        if resource is None:
            raise NotFoundError("resource")
        if valid_to is not None and valid_to < valid_from:
            raise DomainValidationError("valid_to раньше valid_from")
        windows = await uow.windows.active_for(resource_id)
        validate_cycle(list(template.cycle), {w.code for w in windows})
        async with unique_guard(uow, "period", "у сотрудника уже есть назначение графика на этот период"):
            assignment = await uow.assignments.create(
                dto.CreateScheduleAssignmentDTO(
                    organization_id=actor.organization_id,
                    employee_id=employee_id,
                    template_id=template_id,
                    resource_id=resource_id,
                    anchor_date=anchor_date,
                    valid_from=valid_from,
                    valid_to=valid_to,
                    created_by=actor.employee_id,
                )
            )
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.SCHEDULE_ASSIGNMENT,
            entity_id=assignment.id,
            action="create",
            diff={"employee_id": {"to": str(employee_id)}},
        )
        return assignment

    async def end_assignment(
        self, uow: ShiftsUnitOfWork, actor: Actor, assignment_id: UUID, valid_to: date
    ) -> m.ScheduleAssignment:
        """Завершение назначения открывает будущие плановые места сотрудника на ресурсе назначения."""
        require_admin(actor)
        assignment = await uow.assignments.get_by_id(assignment_id)
        if assignment is None:
            raise NotFoundError("assignment")
        if valid_to < assignment.valid_from:
            raise DomainValidationError("valid_to раньше valid_from")
        updated = await uow.assignments.update(assignment_id, dto.UpdateScheduleAssignmentDTO(valid_to=valid_to))
        assert updated is not None  # noqa: S101  # найден выше
        now = utc_now()
        organization = await uow.organizations.get_by_id(actor.organization_id)
        tz = zone(organization.timezone if organization else "UTC")
        cutoff = datetime.combine(valid_to + timedelta(days=1), datetime.min.time(), tzinfo=tz)
        opened = []
        for seat, duty in await uow.seats.future_of_employee(assignment.employee_id, max(now, cutoff)):
            if duty.resource_id != assignment.resource_id:
                continue
            locked = await uow.seats.lock(seat.id)
            assert locked is not None  # noqa: S101  # выбрана выше
            await self._engine.transition(
                uow,
                locked,
                status=e.SeatStatus.OPEN,
                source=e.VersionSource.SYSTEM,
                now=now,
                actor_id=actor.employee_id,
                reason_code=e.ReasonCode.SCHEDULE_ENDED,
            )
            opened.append((locked, duty))
        await self._start_searches(uow, opened, now)
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.SCHEDULE_ASSIGNMENT,
            entity_id=assignment_id,
            action="update",
            diff={"valid_to": {"to": valid_to.isoformat()}},
        )
        return updated

    async def list_assignments(self, uow: ShiftsUnitOfWork, actor: Actor) -> list[m.ScheduleAssignment]:
        require_admin(actor)
        return await uow.assignments.list_by_org(actor.organization_id)

    # ------------------------------------------------- конструктор графика (ADR 0024)

    async def list_windows(self, uow: ShiftsUnitOfWork, actor: Actor) -> list[WindowCatalogView]:
        """Каталог активных окон организации: код с временем, ресурсом и объектом."""
        require_admin(actor)
        return [
            WindowCatalogView(
                window_id=window.id,
                resource_id=window.resource_id,
                resource_name=resource_name,
                site_name=site_name,
                code=window.code,
                starts_local=window.starts_local,
                duration_minutes=window.duration_minutes,
                paid_minutes=window.paid_minutes,
            )
            for window, resource_name, site_name in await uow.windows.catalog(actor.organization_id)
        ]

    async def _assignment_for_edit(
        self, uow: ShiftsUnitOfWork, actor: Actor, assignment_id: UUID
    ) -> tuple[m.ScheduleAssignment, m.Resource, m.Site]:
        require_admin(actor)
        assignment = await uow.assignments.get_by_id(assignment_id)
        if assignment is None or assignment.organization_id != actor.organization_id:
            raise NotFoundError("assignment")
        resource = await uow.resources.get_by_id(assignment.resource_id)
        site = await uow.sites.get_by_id(resource.site_id) if resource is not None else None
        if resource is None or site is None:  # pragma: no cover  # назначение создаётся только на живой ресурс
            raise NotFoundError("resource")
        return assignment, resource, site

    async def _org_today(self, uow: ShiftsUnitOfWork, actor: Actor) -> date:
        organization = await uow.organizations.get_by_id(actor.organization_id)
        return utc_now().astimezone(zone(organization.timezone if organization else "UTC")).date()

    @staticmethod
    def _check_day(assignment: m.ScheduleAssignment, day: date, today: date) -> None:
        """Прошлое правится через наряд, а не через график; день должен попадать в период назначения."""
        if day < today:
            raise DomainValidationError("правка дня возможна начиная с сегодняшнего")
        if day < assignment.valid_from or (assignment.valid_to is not None and day > assignment.valid_to):
            raise DomainValidationError("день вне периода назначения")

    async def assignment_plan(
        self, uow: ShiftsUnitOfWork, actor: Actor, assignment_id: UUID, *, start: date, end: date
    ) -> list[PlanDayView]:
        """План назначения по дням: токен цикла или правка, окно, время и уже созданное место сотрудника."""
        assignment, resource, site = await self._assignment_for_edit(uow, actor, assignment_id)
        if end < start:
            raise DomainValidationError("конец периода раньше начала")
        if (end - start).days + 1 > MAX_PLAN_DAYS:
            raise DomainValidationError(f"период плана больше {MAX_PLAN_DAYS} дней")
        template = await uow.templates.get_by_id(assignment.template_id)
        if template is None:  # pragma: no cover  # назначение создаётся только на живой шаблон
            raise NotFoundError("template")
        rows = {row.day: row for row in await uow.schedule_exceptions.in_range([assignment.id], start, end)}
        overrides = {day: row.window_code for day, row in rows.items()}
        windows = {w.code: w for w in await uow.windows.active_for(resource.id)}
        tz = zone(site.timezone)
        seats = {
            duty.duty_date: (seat, duty)
            for seat, duty in await uow.seats.seats_with_duties(
                actor.organization_id,
                start=datetime.combine(start, dtime.min, tzinfo=tz),
                end=datetime.combine(end + timedelta(days=1), dtime.min, tzinfo=tz),
                employee_id=assignment.employee_id,
                resource_ids=[resource.id],
            )
        }
        plan: list[PlanDayView] = []
        day = max(start, assignment.valid_from)
        last = min(end, assignment.valid_to) if assignment.valid_to else end
        while day <= last:
            token = day_token(list(template.cycle), assignment.anchor_date, day, overrides)
            code = None if token == OFF_DAY else token
            shift_window = windows.get(code) if code else None
            bounds = (
                window_bounds(day, shift_window.starts_local, shift_window.duration_minutes, tz)
                if shift_window
                else (None, None)
            )
            placed = seats.get(day)
            plan.append(
                PlanDayView(
                    day=day,
                    window_code=code,
                    source="exception" if day in overrides else "cycle",
                    starts_at=bounds[0],
                    ends_at=bounds[1],
                    duty_id=placed[1].id if placed else None,
                    seat_id=placed[0].id if placed else None,
                    seat_status=placed[0].current_status if placed else None,
                    comment=rows[day].comment if day in rows else None,
                )
            )
            day += timedelta(days=1)
        return plan

    async def set_exception(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        assignment_id: UUID,
        day: date,
        *,
        window_code: str | None,
        comment: str | None,
    ) -> ExceptionApplied:
        """Правка дня: окно вместо цикла или выходной. Применяется сразу, а не ночной генерацией."""
        assignment, resource, site = await self._assignment_for_edit(uow, actor, assignment_id)
        self._check_day(assignment, day, await self._org_today(uow, actor))
        if window_code is not None and window_code not in {w.code for w in await uow.windows.active_for(resource.id)}:
            raise DomainValidationError(f"у ресурса нет действующего окна {window_code}")
        existing = await uow.schedule_exceptions.find_day(assignment_id, day)
        if existing is None:
            async with unique_guard(uow, "day", "правка на этот день уже есть"):
                row = await uow.schedule_exceptions.create(
                    dto.CreateScheduleExceptionDTO(
                        organization_id=actor.organization_id,
                        assignment_id=assignment_id,
                        day=day,
                        window_code=window_code,
                        comment=comment,
                        created_by=actor.employee_id,
                    )
                )
        else:
            updated = await uow.schedule_exceptions.update(
                existing.id, dto.UpdateScheduleExceptionDTO(window_code=window_code, comment=comment)
            )
            assert updated is not None  # noqa: S101  # строка выбрана выше
            row = updated
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.SCHEDULE_EXCEPTION,
            entity_id=row.id,
            action="create" if existing is None else "update",
            diff={"day": {"to": day.isoformat()}, "window_code": {"to": window_code or OFF_DAY}},
        )
        return await self._apply_day(
            uow, actor, assignment=assignment, resource=resource, site=site, day=day, window_code=window_code
        )

    async def drop_exception(
        self, uow: ShiftsUnitOfWork, actor: Actor, assignment_id: UUID, day: date
    ) -> ExceptionApplied:
        """Возврат дня к циклу шаблона: правка удаляется, день пересчитывается по циклу."""
        assignment, resource, site = await self._assignment_for_edit(uow, actor, assignment_id)
        self._check_day(assignment, day, await self._org_today(uow, actor))
        existing = await uow.schedule_exceptions.find_day(assignment_id, day)
        if existing is None:
            raise NotFoundError("schedule_exception")
        await uow.schedule_exceptions.delete(existing.id)
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.SCHEDULE_EXCEPTION,
            entity_id=existing.id,
            action="delete",
            diff={"day": {"from": day.isoformat()}},
        )
        template = await uow.templates.get_by_id(assignment.template_id)
        if template is None:  # pragma: no cover  # назначение создаётся только на живой шаблон
            raise NotFoundError("template")
        token = day_token(list(template.cycle), assignment.anchor_date, day, {})
        return await self._apply_day(
            uow,
            actor,
            assignment=assignment,
            resource=resource,
            site=site,
            day=day,
            window_code=None if token == OFF_DAY else token,
        )

    async def _apply_day(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        *,
        assignment: m.ScheduleAssignment,
        resource: m.Resource,
        site: m.Site,
        day: date,
        window_code: str | None,
    ) -> ExceptionApplied:
        """Смены этого дня приводятся к правке: лишнее место освобождается, нужное создаётся.

        Место того же окна не трогаем — иначе смена статуса и поиск запускались бы на ровном месте.
        """
        report = GenerationReport()
        now = utc_now()
        opened = await self._engine.open_future_seats(
            uow,
            employee_id=assignment.employee_id,
            reason_code=e.ReasonCode.SCHEDULE_EXCEPTION,
            actor_id=actor.employee_id,
            now=now,
            resource_ids={resource.id},
            day=day,
            except_window_code=window_code,
        )
        await self._start_searches(uow, opened, now)
        released = len(opened)
        if window_code is not None:
            settings = await uow.settings.get_by_id(actor.organization_id)
            if settings is None:  # pragma: no cover  # настройки создаются с организацией
                raise NotFoundError("settings")
            await self._fill_demand(
                uow,
                actor.organization_id,
                settings=settings,
                resources={resource.id: resource},
                sites={site.id: site},
                demand={(resource.id, day, window_code): [assignment.employee_id]},
                report=report,
            )
        return ExceptionApplied(
            day=day,
            window_code=window_code,
            duties_created=report.duties_created,
            seats_created=report.seats_created,
            released_seats=released,
        )

    # ------------------------------------------------------------ генерация

    async def generate_duties(self, uow: ShiftsUnitOfWork, organization_id: UUID, today: date) -> GenerationReport:
        """Идемпотентно: наряд и места создаются, если их нет; занятые места не трогаются."""
        report = GenerationReport()
        settings = await uow.settings.get_by_id(organization_id)
        if settings is None:  # pragma: no cover  # настройки создаются с организацией
            return report
        horizon_end = today + timedelta(days=settings.planning_horizon_days)
        assignments = await uow.assignments.active_in_range(organization_id, today, horizon_end)
        templates = {t.id: t for t in await uow.templates.list_by_org(organization_id)}
        resources = {r.id: r for r in await uow.resources.list_by_org(organization_id)}
        sites = {s.id: s for s in await uow.sites.list_by_org(organization_id)}
        overrides = await self._overrides(uow, assignments, today, horizon_end)
        demand: dict[tuple[UUID, date, str], list[UUID]] = {}
        for assignment in assignments:
            template = templates.get(assignment.template_id)
            resource = resources.get(assignment.resource_id)
            if template is None or resource is None or not template.is_active or not resource.is_active:
                continue
            day = max(today, assignment.valid_from)
            last = min(horizon_end, assignment.valid_to) if assignment.valid_to else horizon_end
            days = overrides.get(assignment.id, {})
            while day <= last:
                token = day_token(list(template.cycle), assignment.anchor_date, day, days)
                if token != OFF_DAY:
                    demand.setdefault((resource.id, day, token), []).append(assignment.employee_id)
                day += timedelta(days=1)
        await self._fill_demand(
            uow, organization_id, settings=settings, resources=resources, sites=sites, demand=demand, report=report
        )
        return report

    @staticmethod
    async def _overrides(
        uow: ShiftsUnitOfWork, assignments: list[m.ScheduleAssignment], start: date, end: date
    ) -> dict[UUID, dict[date, str | None]]:
        """Исключения назначений за период: день → код окна либо None (выходной). ADR 0024."""
        rows = await uow.schedule_exceptions.in_range([a.id for a in assignments], start, end)
        found: dict[UUID, dict[date, str | None]] = {}
        for row in rows:
            found.setdefault(row.assignment_id, {})[row.day] = row.window_code
        return found

    async def _fill_demand(  # закрытие спроса: ветвление по позициям читается линейно
        self,
        uow: ShiftsUnitOfWork,
        organization_id: UUID,
        *,
        settings: m.OrganizationSettings,
        resources: dict[UUID, m.Resource],
        sites: dict[UUID, m.Site],
        demand: dict[tuple[UUID, date, str], list[UUID]],
        report: GenerationReport,
    ) -> None:
        """Создаёт недостающие наряды и места под спрос; занятые места не трогает."""
        windows_cache: dict[UUID, dict[str, m.ShiftWindow]] = {}
        now = utc_now()
        for (resource_id, day, code), employee_ids in sorted(
            demand.items(), key=lambda kv: (str(kv[0][0]), kv[0][1], kv[0][2])
        ):
            resource = resources[resource_id]
            if resource_id not in windows_cache:
                windows_cache[resource_id] = {w.code: w for w in await uow.windows.active_for(resource_id)}
            shift_window = windows_cache[resource_id].get(code)
            if shift_window is None:
                continue
            site = sites[resource.site_id]
            starts_at, ends_at = window_bounds(
                day, shift_window.starts_local, shift_window.duration_minutes, zone(site.timezone)
            )
            duty = await uow.duties.find(resource_id, day, code)
            if duty is None:
                duty = await uow.duties.create(
                    dto.CreateDutyDTO(
                        organization_id=organization_id,
                        resource_id=resource_id,
                        window_code=code,
                        duty_date=day,
                        starts_at=starts_at,
                        ends_at=ends_at,
                        paid_minutes=shift_window.paid_minutes,
                        required_headcount=resource.headcount,
                    )
                )
                report.duties_created += 1
            seats = await uow.seats.by_duty(duty.id)
            placed = {s.current_employee_id for s in seats if s.current_employee_id is not None}
            waiting = [emp for emp in employee_ids if emp not in placed]
            for position in range(1, duty.required_headcount + 1):
                if any(s.position == position for s in seats):
                    continue
                employee_id = waiting.pop(0) if waiting else None
                status = e.SeatStatus.OPEN if employee_id is None else e.SeatStatus.PLANNED
                if employee_id is not None and starts_at - now <= timedelta(hours=settings.confirmation_lead_hours):
                    status = e.SeatStatus.CONFIRMED
                await self._engine.create_first_version(
                    uow,
                    duty=duty,
                    position=position,
                    employee_id=employee_id,
                    status=status,
                    source=e.VersionSource.TEMPLATE,
                    now=now,
                )
                report.seats_created += 1
            if waiting:
                report.conflicts.append((resource_id, day))
                await self._notifications.notify_roles(
                    uow,
                    kind=e.NotificationKind.SCHEDULE_CONFLICT,
                    organization_id=organization_id,
                    params={"resource_name": resource.name, "site_name": site.name, "duty_date_local": day.isoformat()},
                    now=now,
                )

    # ------------------------------------------------------------ чтение

    async def _scope_resources(
        self, uow: ShiftsUnitOfWork, actor: Actor, *, team_id: UUID | None, site_id: UUID | None
    ) -> list[UUID] | None:
        scope = await commanded_resource_ids(uow, actor)
        if actor.role is e.EmployeeRole.GUARD:
            raise ForbiddenError("наряды команды доступны командиру и администратору")
        resources = await uow.resources.list_by_org(actor.organization_id, site_id=site_id)
        ids = [r.id for r in resources if (team_id is None or r.team_id == team_id)]
        if scope is not None:
            ids = [rid for rid in ids if rid in scope]
        return ids

    async def list_duty_seats(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        *,
        start: datetime,
        end: datetime,
        team_id: UUID | None,
        site_id: UUID | None,
    ) -> list[SeatView]:
        ids = await self._scope_resources(uow, actor, team_id=team_id, site_id=site_id)
        pairs = await uow.seats.seats_with_duties(actor.organization_id, start=start, end=end, resource_ids=ids)
        people = await subordinate_ids(uow, actor)
        if people and team_id is None and site_id is None:  # ADR 0021: места подчинённых на чужих постах
            seen = {seat.id for seat, _ in pairs}
            extra = await uow.seats.seats_with_duties(
                actor.organization_id, start=start, end=end, employee_ids=list(people)
            )
            vacant = await uow.seats.seats_with_duties(
                actor.organization_id, start=start, end=end, statuses=OPEN_STATUSES
            )
            last = await uow.versions.last_employee_of({seat.id for seat, _ in vacant})
            extra += [(seat, duty) for seat, duty in vacant if last.get(seat.id) in people]
            for seat, duty in extra:
                if seat.id not in seen:
                    seen.add(seat.id)
                    pairs.append((seat, duty))
            pairs.sort(key=lambda pair: (pair[1].starts_at, pair[0].position))
        return await seat_views(uow, pairs)

    async def employee_summary(self, uow: ShiftsUnitOfWork, actor: Actor, employee_id: UUID) -> EmployeeSummary:
        """ADR 0022: командиру — о подчинённых, администратору — о любом, сотруднику — о себе."""
        if employee_id != actor.employee_id and not actor.is_admin:
            people = await subordinate_ids(uow, actor) or set()
            if employee_id not in people:
                raise ForbiddenError("сводка другого сотрудника недоступна")
        if await uow.employees.get_in_org(actor.organization_id, employee_id) is None:
            raise NotFoundError("employee")
        now = utc_now()
        settings = await uow.settings.get_by_id(actor.organization_id)
        organization = await uow.organizations.get_by_id(actor.organization_id)
        assert settings is not None and organization is not None  # noqa: S101  # создаются вместе с организацией
        policy = await uow.labor_policies.get_by_id(actor.organization_id)
        period = policy.accounting_period if policy else e.AccountingPeriod.MONTH
        workload = await uow.workloads.get_by_id(employee_id)
        start = (
            workload.period_start
            if workload
            else period_start_for(now.astimezone(zone(organization.timezone)).date(), period)
        )
        months = len(period_months(start, period))
        period_end = date(start.year + (start.month + months - 1) // 12, (start.month + months - 1) % 12 + 1, 1)
        paid = workload.period_paid_minutes if workload else 0
        norm = (workload.period_norm_minutes if workload else 0) or None
        since = now - SUMMARY_WINDOW
        reported = await uow.absences.in_range(
            actor.organization_id, since, now + timedelta(days=1)
        )  # конец включительно
        absences = [a for a in reported if a.employee_id == employee_id]
        no_shows = await uow.seats.seats_with_duties(
            actor.organization_id, start=since, end=now, statuses=(e.SeatStatus.NO_SHOW,), employee_id=employee_id
        )
        planned = [
            (seat, duty)
            for seat, duty in await uow.seats.future_of_employee(employee_id, now)
            if seat.current_status is e.SeatStatus.PLANNED
        ]
        deadline = timedelta(hours=settings.confirmation_deadline_hours)
        declined_open = await uow.absences.vacant_seats_of(
            actor.organization_id, employee_id, start=now, end=now + timedelta(days=settings.planning_horizon_days)
        )
        return EmployeeSummary(
            employee_id=employee_id,
            period_start=start,
            period_end=period_end,
            paid_minutes=paid,
            norm_minutes=norm,
            load_percent=round(paid * 100 / norm) if norm else None,
            extra_shifts=workload.extra_shifts_in_period if workload else 0,
            absences=len(absences),
            absences_under_2h=sum(1 for a in absences if a.lead_minutes < LATE_ABSENCE_MINUTES),
            no_shows=len(no_shows),
            last_absence_at=max((a.reported_at for a in absences), default=None),
            next_confirmation=(
                NextConfirmation(planned[0][0].id, planned[0][1].starts_at, planned[0][1].starts_at - deadline)
                if planned
                else None
            ),
            declined_open=len(declined_open),
            unconfirmed_soon=sum(1 for _, duty in planned if duty.starts_at - now < ACTION_WINDOW),
        )

    async def assignable_for_seat(self, uow: ShiftsUnitOfWork, actor: Actor, seat_id: UUID) -> list[AssignableView]:
        """ADR 0022: кого можно поставить на место — с результатом правил, как при ручном назначении."""
        if actor.role is e.EmployeeRole.GUARD:
            raise ForbiddenError("список назначения доступен командиру и администратору")
        pair = await uow.seats.with_duty(seat_id)
        if pair is None:
            raise NotFoundError("seat")
        seat, duty = pair
        await require_seat_scope(uow, actor, seat, duty)
        people = await subordinate_ids(uow, actor)
        employees = [
            emp
            for emp in await uow.employees.schedulable_active(actor.organization_id)
            if people is None or emp.id in people
        ]
        rows: list[AssignableView] = []
        for employee in employees:
            evaluation = await self._engine.evaluate(uow, employee, seat, duty, automatic=False, own_return=True)
            rows.append(
                AssignableView(
                    employee_id=employee.id,
                    full_name=employee.full_name,
                    eligible=evaluation.eligible,
                    excluded_by=[*evaluation.excluded_by, *evaluation.blocked_by],
                    warnings=list(evaluation.warnings),
                    rest_before_minutes=evaluation.rest_before_minutes,
                )
            )
        rows.sort(key=lambda r: (not r.eligible, len(r.warnings) > 0, r.full_name))
        return rows

    async def list_my_seats(
        self, uow: ShiftsUnitOfWork, actor: Actor, *, start: datetime, end: datetime
    ) -> list[SeatView]:
        """Свои места плюс места, от которых сотрудник отказался и которые ещё свободны (ADR 0015)."""
        pairs = await uow.seats.seats_with_duties(
            actor.organization_id, start=start, end=end, employee_id=actor.employee_id
        )
        declined = await uow.absences.vacant_seats_of(actor.organization_id, actor.employee_id, start=start, end=end)
        merged = sorted(
            [*pairs, *((seat, duty) for seat, duty, _ in declined)],
            key=lambda pair: (pair[1].starts_at, pair[0].position),
        )
        absences = {seat.id: absence for seat, _, absence in declined}
        return await seat_views(uow, merged, viewer_employee_id=actor.employee_id, absences=absences)

    async def list_employee_seats(
        self, uow: ShiftsUnitOfWork, actor: Actor, employee_id: UUID, *, start: datetime, end: datetime
    ) -> list[SeatView]:
        """График сотрудника: администратору — любой, командиру — только состав своих команд."""
        if employee_id != actor.employee_id and not actor.is_admin:
            if not actor.is_commander:
                raise ForbiddenError("график другого сотрудника недоступен")
            team_id = await uow.team_members.team_of(employee_id)
            if team_id is None or team_id not in set(await uow.teams.commanded_by(actor.employee_id)):
                raise ForbiddenError("сотрудник вне области командира")
        if await uow.employees.get_in_org(actor.organization_id, employee_id) is None:
            raise NotFoundError("employee")
        pairs = await uow.seats.seats_with_duties(actor.organization_id, start=start, end=end, employee_id=employee_id)
        return await seat_views(uow, pairs, viewer_employee_id=actor.employee_id)

    async def board(self, uow: ShiftsUnitOfWork, actor: Actor, *, start: datetime, end: datetime) -> list[SeatView]:
        """Открытые места, доступные вызывающему: фильтры и block скрывают, warn показывается."""
        if not actor.is_schedulable:
            raise ForbiddenError("доска доступна сотрудникам в графике")
        employee = await uow.employees.get_by_id(actor.employee_id)
        assert employee is not None  # noqa: S101  # актор существует
        pairs = await uow.seats.seats_with_duties(actor.organization_id, start=start, end=end, statuses=OPEN_STATUSES)
        visible: list[tuple[m.Seat, m.Duty]] = []
        warnings: dict[UUID, list[str]] = {}
        for seat, duty in pairs:  # отмена наряда переводит места в cancelled — открытых у него нет
            evaluation = await self._engine.evaluate(uow, employee, seat, duty, automatic=False)
            if evaluation.eligible:
                visible.append((seat, duty))
                warnings[seat.id] = list(evaluation.warnings)
        return await seat_views(uow, visible, viewer_employee_id=actor.employee_id, hide_others=True, warnings=warnings)

    async def get_seat(
        self, uow: ShiftsUnitOfWork, actor: Actor, seat_id: UUID
    ) -> tuple[SeatView, list[m.SeatVersion]]:
        pair = await uow.seats.with_duty(seat_id)
        if pair is None:
            raise NotFoundError("seat")
        seat, duty = pair
        hide = False
        if actor.role is e.EmployeeRole.GUARD:
            same_duty = any(s.current_employee_id == actor.employee_id for s in await uow.seats.by_duty(duty.id))
            if (
                seat.current_employee_id != actor.employee_id
                and not same_duty
                and seat.current_status not in OPEN_STATUSES
            ):
                raise NotFoundError("seat")
            hide = seat.current_employee_id != actor.employee_id and not same_duty
        elif actor.is_commander:
            await require_seat_scope(uow, actor, seat, duty)
        views = await seat_views(uow, [(seat, duty)], viewer_employee_id=actor.employee_id, hide_others=hide)
        history = await uow.versions.history(seat.id) if not hide else []
        return views[0], history

    # ------------------------------------------------------------ операции с местом

    async def _load_locked(
        self, uow: ShiftsUnitOfWork, seat_id: UUID, base_version_no: int
    ) -> tuple[m.Seat, m.Duty, m.SeatVersion]:
        seat = await uow.seats.lock(seat_id)
        if seat is None:
            raise NotFoundError("seat")
        duty = await uow.duties.get_by_id(seat.duty_id)
        current = await uow.versions.get_by_id(seat.current_version_id)
        assert duty is not None and current is not None  # noqa: S101  # FK
        if current.version_no != base_version_no:
            raise SeatStateConflictError(
                "base_version_no устарел",
                details={"current_status": seat.current_status.value, "current_version_no": current.version_no},
            )
        return seat, duty, current

    async def _start_searches(self, uow: ShiftsUnitOfWork, opened: list[tuple[m.Seat, m.Duty]], now: datetime) -> None:
        if not opened:
            return
        settings = await uow.settings.get_by_id(opened[0][0].organization_id)
        assert settings is not None  # noqa: S101  # настройки есть у каждой организации
        for seat, duty in opened:
            await self._outreach.open_search_if_due(uow, seat, duty, settings, now)

    async def book(self, uow: ShiftsUnitOfWork, actor: Actor, seat_id: UUID, base_version_no: int) -> SeatView:
        if not actor.is_schedulable or actor.role not in (e.EmployeeRole.GUARD, e.EmployeeRole.COMMANDER):
            raise ForbiddenError("бронирование доступно сотрудникам в графике")
        await self._engine.assign(
            uow,
            seat_id=seat_id,
            employee_id=actor.employee_id,
            source=e.VersionSource.BOOKING,
            actor=actor,
            base_version_no=base_version_no,
        )
        return await self._view(uow, seat_id, viewer=actor.employee_id)

    async def assign(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        seat_id: UUID,
        *,
        base_version_no: int,
        employee_id: UUID,
        comment: str | None,
    ) -> SeatView:
        pair = await uow.seats.with_duty(seat_id)
        if pair is None:
            raise NotFoundError("seat")
        await require_seat_scope(uow, actor, pair[0], pair[1])
        await self._engine.assign(
            uow,
            seat_id=seat_id,
            employee_id=employee_id,
            source=e.VersionSource.MANUAL,
            actor=actor,
            base_version_no=base_version_no,
            comment=comment,
        )
        return await self._view(uow, seat_id, viewer=actor.employee_id)

    async def report_absence(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        seat_id: UUID,
        *,
        base_version_no: int,
        reason_code: e.ReasonCode,
        comment: str | None,
    ) -> tuple[SeatView, m.Search | None]:
        seat, duty, _ = await self._load_locked(uow, seat_id, base_version_no)
        await require_seat_scope(uow, actor, seat, duty)
        return await self._open_for_absence(
            uow,
            seat,
            duty,
            reason_code=reason_code,
            comment=comment,
            actor_id=actor.employee_id,
            source=e.VersionSource.MANUAL,
            reported_via=e.ReportedVia.ADMIN if actor.is_admin else e.ReportedVia.COMMANDER,
        )

    async def decline(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        seat_id: UUID,
        *,
        base_version_no: int,
        reason_code: e.ReasonCode,
        comment: str | None,
    ) -> tuple[SeatView, m.Search | None]:
        seat, duty, current = await self._load_locked(uow, seat_id, base_version_no)
        if seat.current_employee_id != actor.employee_id:
            raise ForbiddenError("отказаться можно только от своей смены")
        result = await self._open_for_absence(
            uow,
            seat,
            duty,
            reason_code=reason_code,
            comment=comment,
            actor_id=actor.employee_id,
            source=e.VersionSource.CONFIRMATION,
            reported_via=e.ReportedVia.CONFIRMATION_INAPP,
        )
        await self._outreach.record_confirmation_answer(uow, current.id, e.ConfirmationAnswer.NO, utc_now())
        return result

    async def _open_for_absence(
        self,
        uow: ShiftsUnitOfWork,
        seat: m.Seat,
        duty: m.Duty,
        *,
        reason_code: e.ReasonCode,
        comment: str | None,
        actor_id: UUID,
        source: e.VersionSource,
        reported_via: e.ReportedVia,
    ) -> tuple[SeatView, m.Search | None]:
        now = utc_now()
        if reason_code not in ABSENCE_REASONS:
            raise DomainValidationError("reason_code невыхода: sick, family, transport, other")
        if seat.current_status not in OCCUPIED:
            raise SeatStateConflictError(
                "невыход фиксируется для planned/confirmed", details={"current_status": seat.current_status.value}
            )
        if now >= duty.starts_at:
            raise SeatStateConflictError(
                "смена началась: используйте attendance", details={"current_status": seat.current_status.value}
            )
        employee_id = seat.current_employee_id
        assert employee_id is not None  # noqa: S101  # OCCUPIED ⇒ сотрудник есть
        version = await self._engine.transition(
            uow,
            seat,
            status=e.SeatStatus.OPEN,
            source=source,
            now=now,
            actor_id=actor_id,
            reason_code=reason_code,
            comment=comment,
        )
        await uow.absences.create(
            dto.CreateAbsenceDTO(
                organization_id=seat.organization_id,
                seat_id=seat.id,
                seat_version_id=version.id,
                employee_id=employee_id,
                reported_via=reported_via,
                reason_code=reason_code,
                comment=comment,
                reported_at=now,
                lead_minutes=int((duty.starts_at - now).total_seconds() // 60),
            )
        )
        settings = await uow.settings.get_by_id(seat.organization_id)
        assert settings is not None  # noqa: S101  # настройки есть у каждой организации
        search = await self._outreach.open_search_if_due(uow, seat, duty, settings, now)
        view = await self._view(uow, seat.id, viewer=actor_id)
        return view, search

    async def confirm(self, uow: ShiftsUnitOfWork, actor: Actor, seat_id: UUID, base_version_no: int) -> SeatView:
        seat, _, current = await self._load_locked(uow, seat_id, base_version_no)
        if seat.current_employee_id != actor.employee_id:
            raise ForbiddenError("подтвердить можно только свою смену")
        if seat.current_status is not e.SeatStatus.PLANNED:
            raise SeatStateConflictError(
                "подтверждение возможно из статуса planned", details={"current_status": seat.current_status.value}
            )
        now = utc_now()
        await self._engine.transition(
            uow,
            seat,
            status=e.SeatStatus.CONFIRMED,
            source=e.VersionSource.CONFIRMATION,
            now=now,
            employee_id=actor.employee_id,
            actor_id=actor.employee_id,
        )
        await self._outreach.record_confirmation_answer(uow, current.id, e.ConfirmationAnswer.YES, now)
        return await self._view(uow, seat_id, viewer=actor.employee_id)

    async def attendance(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        seat_id: UUID,
        *,
        base_version_no: int,
        result: e.AttendanceResult,
        search_replacement: bool,
        comment: str | None,
    ) -> tuple[SeatView, SeatView | None]:
        seat, duty, _ = await self._load_locked(uow, seat_id, base_version_no)
        await require_seat_scope(uow, actor, seat, duty)
        now = utc_now()
        if now < duty.starts_at:
            raise SeatStateConflictError(
                "факт выхода не раньше начала смены", details={"current_status": seat.current_status.value}
            )
        if seat.current_status not in OCCUPIED:
            raise SeatStateConflictError(
                "факт выхода только для planned/confirmed", details={"current_status": seat.current_status.value}
            )
        employee_id = seat.current_employee_id
        status = e.SeatStatus.COMPLETED if result is e.AttendanceResult.COMPLETED else e.SeatStatus.NO_SHOW
        await self._engine.transition(
            uow,
            seat,
            status=status,
            source=e.VersionSource.ATTENDANCE,
            now=now,
            employee_id=employee_id,
            actor_id=actor.employee_id,
            comment=comment,
        )
        replacement: SeatView | None = None
        if result is e.AttendanceResult.NO_SHOW and search_replacement:
            if duty.ends_at - now < timedelta(minutes=REMAINDER_REPLACEMENT_MIN_MINUTES):
                raise SeatStateConflictError("до конца смены меньше часа", details={"current_status": status.value})
            await self._engine.transition(
                uow,
                seat,
                status=e.SeatStatus.OPEN,
                source=e.VersionSource.MANUAL,
                now=now,
                actor_id=actor.employee_id,
                reason_code=e.ReasonCode.NO_SHOW_REPLACEMENT,
                effective_from=now,
            )
            settings = await uow.settings.get_by_id(seat.organization_id)
            assert settings is not None  # noqa: S101  # настройки есть у каждой организации
            await self._outreach.open_search_if_due(uow, seat, duty, settings, now, force=True)
            replacement = await self._view(uow, seat_id, viewer=actor.employee_id)
        view = await self._view(uow, seat_id, viewer=actor.employee_id) if replacement is None else replacement
        return view, replacement

    async def auto_complete(self, uow: ShiftsUnitOfWork, organization_id: UUID) -> int:
        settings = await uow.settings.get_by_id(organization_id)
        if settings is None or settings.attendance_auto_complete_hours is None:
            return 0
        now = utc_now()
        threshold = now - timedelta(hours=settings.attendance_auto_complete_hours)
        count = 0
        for seat in await uow.seats.auto_complete_candidates(organization_id, threshold):
            locked = await uow.seats.lock(seat.id)
            if locked is None or locked.current_status not in OCCUPIED:  # pragma: no cover  # гонка с отметкой
                continue
            await self._engine.transition(
                uow,
                locked,
                status=e.SeatStatus.COMPLETED,
                source=e.VersionSource.SYSTEM,
                now=now,
                employee_id=locked.current_employee_id,
            )
            count += 1
        return count

    async def cancel_duty(self, uow: ShiftsUnitOfWork, actor: Actor, duty_id: UUID) -> m.Duty:
        require_admin(actor)
        duty = await uow.duties.get_by_id(duty_id)
        if duty is None:
            raise NotFoundError("duty")
        if duty.status is e.DutyStatus.CANCELLED:
            raise SeatStateConflictError("наряд уже отменён", details={"current_status": "cancelled"})
        now = utc_now()
        for seat in await uow.seats.by_duty(duty.id):
            locked = await uow.seats.lock(seat.id)
            assert locked is not None  # noqa: S101  # выбрана выше
            if locked.current_status in (e.SeatStatus.COMPLETED, e.SeatStatus.CANCELLED, e.SeatStatus.NO_SHOW):
                continue
            search = await uow.searches.active_for_seat(locked.id)
            if search is not None:
                await self._engine.close_search(uow, search, close_reason=e.CloseReason.CANCELLED, now=now)
            await self._engine.transition(
                uow,
                locked,
                status=e.SeatStatus.CANCELLED,
                source=e.VersionSource.MANUAL,
                now=now,
                actor_id=actor.employee_id,
                reason_code=e.ReasonCode.DUTY_CANCELLED,
            )
        updated = await uow.duties.update(
            duty_id, dto.UpdateDutyDTO(status=e.DutyStatus.CANCELLED, cancelled_at=now, cancelled_by=actor.employee_id)
        )
        assert updated is not None  # noqa: S101  # найден выше
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.DUTY,
            entity_id=duty_id,
            action="update",
            diff={"status": {"from": "planned", "to": "cancelled"}},
        )
        return updated

    async def _view(self, uow: ShiftsUnitOfWork, seat_id: UUID, *, viewer: UUID) -> SeatView:
        pair = await uow.seats.with_duty(seat_id)
        assert pair is not None  # noqa: S101  # место существует
        return (await seat_views(uow, [pair], viewer_employee_id=viewer))[0]
