"""Подтверждение перед сменой, поиск замены, эскалация. Контракт — docs/shifts/outreach.md."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from sched_services import utc_now
from sched_services.observability import MetricsRecorder
from src.constants import MAX_PAGE_LIMIT
from src.db import dto, enums as e, models as m
from src.db.uow import ShiftsUnitOfWork
from src.exceptions import DomainValidationError, NotFoundError, SearchActiveError, SeatStateConflictError
from src.services.common import (
    Actor,
    require_seat_scope,
    subordinate_ids,
)
from src.services.events import Aggregate, EventType
from src.services.labor_rules import Evaluation
from src.services.notifications_service import NotificationService
from src.services.schedule import zone
from src.services.seat_engine import SeatEngine
from src.services.views import SearchDetailView, SearchView, search_views


def _params_for(duty: m.Duty, resource: m.Resource, site: m.Site, seat_id: UUID, **extra: Any) -> dict[str, Any]:
    tz = zone(site.timezone)
    local_start = duty.starts_at.astimezone(tz)
    local_end = duty.ends_at.astimezone(tz)
    params: dict[str, Any] = {
        "site_name": site.name,
        "resource_name": resource.name,
        "starts_local": local_start.strftime("%H:%M"),
        "ends_local": local_end.strftime("%H:%M"),
        "duration_hours": round((duty.ends_at - duty.starts_at).total_seconds() / 3600, 1),
        "duty_date_local": local_start.date().isoformat(),
        "seat_id": str(seat_id),
    }
    params.update({k: v for k, v in extra.items() if v is not None})
    return params


class OutreachService:
    """Жизненный цикл поиска и подтверждений; обработчики событий outbox вызывает worker."""

    def __init__(self, metrics: MetricsRecorder, engine: SeatEngine, notifications: NotificationService) -> None:
        self._metrics = metrics
        self._engine = engine
        self._notifications = notifications

    # ------------------------------------------------------------ контекст

    async def _context(
        self, uow: ShiftsUnitOfWork, seat: m.Seat
    ) -> tuple[m.Duty, m.Resource, m.Site, m.OrganizationSettings]:
        duty = await uow.duties.get_by_id(seat.duty_id)
        if duty is None:  # pragma: no cover  # FK гарантирует наряд у места
            raise NotFoundError("duty")
        resource = await uow.resources.get_by_id(duty.resource_id)
        site = await uow.sites.get_by_id(resource.site_id) if resource else None
        settings = await uow.settings.get_by_id(seat.organization_id)
        if resource is None or site is None or settings is None:  # pragma: no cover  # FK и провизия организации
            raise NotFoundError("resource")
        return duty, resource, site, settings

    # ------------------------------------------------------------ подтверждение

    async def schedule_confirmation(
        self, uow: ShiftsUnitOfWork, seat: m.Seat, version: m.SeatVersion, now: datetime
    ) -> None:
        """После назначения со статусом planned: задание confirmation.due на starts_at − lead."""
        duty, _, _, settings = await self._context(uow, seat)
        if not settings.confirmation_enabled or version.status is not e.SeatStatus.PLANNED:
            return
        due = duty.starts_at - timedelta(hours=settings.confirmation_lead_hours)
        await uow.outbox.add(
            EventType.CONFIRMATION_DUE,
            Aggregate.SEAT,
            seat.id,
            {"seat_id": str(seat.id), "seat_version_id": str(version.id), "attempt_no": 1},
            organization_id=seat.organization_id,
            available_at=max(due, now),
        )

    async def on_confirmation_due(
        self, uow: ShiftsUnitOfWork, seat_id: UUID, seat_version_id: UUID, attempt_no: int
    ) -> None:
        seat = await uow.seats.get_by_id(seat_id)
        if (
            seat is None
            or seat.current_version_id != seat_version_id
            or seat.current_status is not e.SeatStatus.PLANNED
        ):
            return  # версия сменилась — уведомление не создаётся (I9)
        duty, resource, site, settings = await self._context(uow, seat)
        now = utc_now()
        deadline = duty.starts_at - timedelta(hours=settings.confirmation_deadline_hours)
        if now >= deadline:
            await self.on_confirmation_deadline(uow, seat_id, seat_version_id)
            return
        assert seat.current_employee_id is not None  # noqa: S101  # planned ⇒ сотрудник есть
        employee = await uow.employees.get_by_id(seat.current_employee_id)
        assert employee is not None  # noqa: S101  # FK
        version = await uow.versions.get_by_id(seat_version_id)
        assert version is not None  # noqa: S101  # проверено выше через current_version_id
        confirmation = await uow.confirmations.create(
            dto.CreateConfirmationDTO(
                organization_id=seat.organization_id,
                seat_id=seat.id,
                seat_version_id=version.id,
                employee_id=employee.id,
                channel=e.DeliveryChannel.INAPP,
                attempt_no=attempt_no,
            )
        )
        params = _params_for(duty, resource, site, seat.id, confirmation_id=str(confirmation.id))
        created = await self._notifications.notify(
            uow, kind=e.NotificationKind.CONFIRMATION, employee=employee, params=params, now=now
        )
        if created:
            await uow.confirmations.update(
                confirmation.id,
                dto.UpdateConfirmationDTO(notification_id=created[0].id, sent_at=now),
            )
            await uow.session.refresh(confirmation)
            confirmation.channel = created[0].channel
            await uow.session.flush()
            self._metrics.inc("shifts_confirmations_total", {"channel": created[0].channel.value, "answer": "sent"})
        next_attempt = attempt_no + 1
        retry_at = now + timedelta(hours=settings.confirmation_retry_hours)
        if next_attempt <= settings.confirmation_max_attempts and retry_at < deadline:
            await uow.outbox.add(
                EventType.CONFIRMATION_DUE,
                Aggregate.SEAT,
                seat.id,
                {"seat_id": str(seat.id), "seat_version_id": str(version.id), "attempt_no": next_attempt},
                organization_id=seat.organization_id,
                available_at=retry_at,
            )
        else:
            await uow.outbox.add(
                EventType.CONFIRMATION_DEADLINE,
                Aggregate.SEAT,
                seat.id,
                {"seat_id": str(seat.id), "seat_version_id": str(version.id)},
                organization_id=seat.organization_id,
                available_at=deadline,
            )

    async def on_confirmation_deadline(self, uow: ShiftsUnitOfWork, seat_id: UUID, seat_version_id: UUID) -> None:
        seat = await uow.seats.get_by_id(seat_id)
        if (
            seat is None
            or seat.current_version_id != seat_version_id
            or seat.current_status is not e.SeatStatus.PLANNED
        ):
            return
        duty, resource, site, settings = await self._context(uow, seat)
        now = utc_now()
        for confirmation in await uow.confirmations.open_for_version(seat_version_id):
            await uow.confirmations.update(
                confirmation.id, dto.UpdateConfirmationDTO(answer=e.ConfirmationAnswer.NO_ANSWER, answered_at=now)
            )
        params = _params_for(duty, resource, site, seat.id)
        if settings.unconfirmed_action is e.UnconfirmedAction.OPEN_SEAT:
            locked = await uow.seats.lock(seat.id)
            assert locked is not None  # noqa: S101  # строка существует
            employee_id = locked.current_employee_id
            assert employee_id is not None  # noqa: S101  # planned ⇒ сотрудник есть
            version = await self._engine.transition(
                uow,
                locked,
                status=e.SeatStatus.OPEN,
                source=e.VersionSource.SYSTEM,
                now=now,
                reason_code=e.ReasonCode.NO_CONFIRMATION,
            )
            await uow.absences.create(
                dto.CreateAbsenceDTO(
                    organization_id=seat.organization_id,
                    seat_id=seat.id,
                    seat_version_id=version.id,
                    employee_id=employee_id,
                    reported_via=e.ReportedVia.SYSTEM,
                    reason_code=e.ReasonCode.NO_CONFIRMATION,
                    reported_at=now,
                    lead_minutes=max(0, int((duty.starts_at - now).total_seconds() // 60)),
                )
            )
            await self.open_search_if_due(uow, locked, duty, settings, now)
        await self._notifications.notify_roles(
            uow,
            kind=e.NotificationKind.UNCONFIRMED,
            organization_id=seat.organization_id,
            params=params,
            commander_id=await self._commander_of(uow, resource),
            roles=(),
            now=now,
        )

    async def record_confirmation_answer(
        self, uow: ShiftsUnitOfWork, seat_version_id: UUID, answer: e.ConfirmationAnswer, now: datetime
    ) -> None:
        for confirmation in await uow.confirmations.open_for_version(seat_version_id):
            await uow.confirmations.update(confirmation.id, dto.UpdateConfirmationDTO(answer=answer, answered_at=now))
            self._metrics.inc(
                "shifts_confirmations_total", {"channel": confirmation.channel.value, "answer": answer.value}
            )

    # ------------------------------------------------------------ поиск

    async def open_search_if_due(
        self,
        uow: ShiftsUnitOfWork,
        seat: m.Seat,
        duty: m.Duty,
        settings: m.OrganizationSettings,
        now: datetime,
        *,
        force: bool = False,
        actor_id: UUID | None = None,
    ) -> m.Search | None:
        """Автостарт в горизонте search_horizon_hours; force — кнопка командира (из open или, ADR 0021, escalated)."""
        if seat.current_status is not e.SeatStatus.OPEN and not (
            force and seat.current_status is e.SeatStatus.ESCALATED
        ):
            return None
        if not force and not settings.auto_search_enabled:
            return None
        if not force and duty.starts_at - now > timedelta(hours=settings.search_horizon_hours):
            return None
        if (
            await uow.searches.active_for_seat(seat.id) is not None
        ):  # pragma: no cover  # статус open исключает активный поиск
            raise SearchActiveError("у места уже есть активный поиск")
        urgent = duty.starts_at - now <= timedelta(hours=settings.urgent_lead_hours)
        cutoff_at = duty.starts_at - timedelta(hours=settings.escalate_before_hours)
        late = cutoff_at <= now  # ADR 0020: срок уже наступил — поиск всё равно идёт, командира предупреждаем сразу
        if late:
            urgent = True
            cutoff_at = duty.ends_at if duty.starts_at <= now else duty.starts_at
        stage = e.SearchStage.BOARD if settings.search_mode is e.SearchMode.BOARD_ONLY else e.SearchStage.MESSENGER
        snapshot = {
            "search_mode": settings.search_mode.value,
            "messenger_wait_minutes": settings.messenger_wait_minutes,
            "escalate_before_hours": settings.escalate_before_hours,
            "urgent_lead_hours": settings.urgent_lead_hours,
            "quiet_hours": [settings.quiet_hours_start.isoformat(), settings.quiet_hours_end.isoformat()],
        }
        search = await uow.searches.create(
            dto.CreateSearchDTO(
                organization_id=seat.organization_id,
                seat_id=seat.id,
                stage=stage,
                urgent=urgent,
                opened_at=now,
                cutoff_at=cutoff_at,
                policy_snapshot=snapshot,
            )
        )
        await self._engine.transition(
            uow,
            seat,
            status=e.SeatStatus.SEARCHING,
            source=e.VersionSource.MANUAL if force else e.VersionSource.SYSTEM,
            now=now,
            search_id=search.id,
            actor_id=actor_id,
        )
        await uow.outbox.add(
            EventType.SEARCH_OPENED,
            Aggregate.SEARCH,
            search.id,
            {"search_id": str(search.id)},
            organization_id=seat.organization_id,
        )
        if late:  # командир узнаёт сразу, поиск при этом продолжается
            await uow.outbox.add(
                EventType.ESCALATION_RAISED,
                Aggregate.SEARCH,
                search.id,
                {"search_id": str(search.id)},
                organization_id=seat.organization_id,
            )
        return search

    async def on_search_opened(self, uow: ShiftsUnitOfWork, search_id: UUID) -> None:
        search = await uow.searches.get_by_id(search_id)
        if search is None or search.state is not e.SearchState.ACTIVE:
            return
        seat = await uow.seats.get_by_id(search.seat_id)
        assert seat is not None  # noqa: S101  # FK
        duty, _, _, _ = await self._context(uow, seat)
        await self.build_candidates(uow, search, seat, duty)
        await uow.outbox.add(  # срок всегда впереди (ADR 0020); просроченное событие воркер обработает сразу
            EventType.SEARCH_CUTOFF,
            Aggregate.SEARCH,
            search.id,
            {"search_id": str(search.id)},
            organization_id=search.organization_id,
            available_at=search.cutoff_at,
        )

    async def build_candidates(
        self, uow: ShiftsUnitOfWork, search: m.Search, seat: m.Seat, duty: m.Duty
    ) -> list[m.SearchCandidate]:
        """Снимок кандидатов с объяснимым порядком (ADR 0009)."""
        resource = await uow.resources.get_by_id(duty.resource_id)
        team_member_ids = set()
        if resource is not None and resource.team_id is not None:
            team_member_ids = {tm.employee_id for tm in await uow.team_members.members_of(resource.team_id)}
        employees = [  # ADR 0018: на выход зовут только охранников; командира и администратора назначают вручную
            emp
            for emp in await uow.employees.schedulable_active(seat.organization_id)
            if emp.role is e.EmployeeRole.GUARD
        ]
        workloads = await uow.workloads.for_employees([emp.id for emp in employees])
        rows: list[tuple[tuple[Any, ...], m.Employee, Evaluation, m.EmployeeWorkload | None]] = []
        for employee in employees:
            evaluation = await self._engine.evaluate(uow, employee, seat, duty, automatic=True)
            workload = workloads.get(employee.id)
            key = (
                0 if employee.id in team_member_ids else 1,
                len(evaluation.warnings),
                workload.extra_shifts_in_period if workload else 0,
                workload.last_offer_at.timestamp() if workload and workload.last_offer_at else float("-inf"),
                -(evaluation.rest_before_minutes if evaluation.rest_before_minutes is not None else 10**9),
                str(employee.id),
            )
            rows.append((key, employee, evaluation, workload))
        rows.sort(key=lambda r: r[0])
        rank = 0
        created: list[m.SearchCandidate] = []
        for _, employee, evaluation, workload in rows:
            eligible = evaluation.eligible
            if eligible:
                rank += 1
            recipient = await self._notifications.recipient_for(uow, employee)
            created.append(
                await uow.candidates.create(
                    dto.CreateSearchCandidateDTO(
                        organization_id=seat.organization_id,
                        search_id=search.id,
                        employee_id=employee.id,
                        in_team=employee.id in team_member_ids,
                        extra_shifts_in_period=workload.extra_shifts_in_period if workload else 0,
                        has_messenger=bool(recipient.messengers),
                        has_voice=recipient.has_voice,
                        rank=rank if eligible else None,
                        excluded_by=list(evaluation.excluded_by) + list(evaluation.blocked_by),
                        warnings=list(evaluation.warnings),
                        last_offer_at=workload.last_offer_at if workload else None,
                        rest_before_minutes=evaluation.rest_before_minutes,
                        rest_after_minutes=evaluation.rest_after_minutes,
                    )
                )
            )
        return created

    async def on_search_cutoff(self, uow: ShiftsUnitOfWork, search_id: UUID) -> None:
        search = await uow.searches.get_by_id(search_id)
        if search is None or search.state is not e.SearchState.ACTIVE:
            return
        await self.escalate(uow, search, utc_now(), close_reason=e.CloseReason.CUTOFF)

    async def escalate(
        self, uow: ShiftsUnitOfWork, search: m.Search, now: datetime, *, close_reason: e.CloseReason
    ) -> None:
        seat = await uow.seats.lock(search.seat_id)
        assert seat is not None  # noqa: S101  # FK
        if seat.current_status is e.SeatStatus.SEARCHING:
            await self._engine.transition(
                uow, seat, status=e.SeatStatus.ESCALATED, source=e.VersionSource.SYSTEM, now=now, search_id=search.id
            )
        await uow.searches.update(search.id, dto.UpdateSearchDTO(stage=e.SearchStage.ESCALATED))
        await self._engine.close_search(uow, search, close_reason=close_reason, now=now)
        await uow.outbox.add(
            EventType.ESCALATION_RAISED,
            Aggregate.SEARCH,
            search.id,
            {"search_id": str(search.id)},
            organization_id=search.organization_id,
        )

    async def on_escalation_raised(self, uow: ShiftsUnitOfWork, search_id: UUID) -> None:
        search = await uow.searches.get_by_id(search_id)
        if search is None:
            return
        seat = await uow.seats.get_by_id(search.seat_id)
        assert seat is not None  # noqa: S101  # FK
        duty, resource, site, _ = await self._context(uow, seat)
        offers = await uow.offers.for_search(search.id)
        summary = [
            {
                "employee_id": str(o.employee_id),
                "channel": o.channel.value,
                "answer": o.answer.value if o.answer else None,
            }
            for o in offers
        ]
        params = _params_for(
            duty,
            resource,
            site,
            seat.id,
            search_id=str(search.id),
            candidates_summary=summary,
            search_active="yes" if search.state is e.SearchState.ACTIVE else "no",  # ADR 0020: срочный поиск ещё идёт
        )
        await self._notifications.notify_roles(
            uow,
            kind=e.NotificationKind.ESCALATION,
            organization_id=search.organization_id,
            params=params,
            commander_id=await self._commander_of(uow, resource),
        )

    async def on_search_filled(self, uow: ShiftsUnitOfWork, search_id: UUID) -> None:
        search = await uow.searches.get_by_id(search_id)
        if search is None:
            return
        now = utc_now()
        await uow.notifications.cancel_queued_for_search(search.id)
        expired = await uow.offers.expire_unanswered(search.id, now)
        seat = await uow.seats.get_by_id(search.seat_id)
        assert seat is not None  # noqa: S101  # FK
        duty, resource, site, _ = await self._context(uow, seat)
        for offer in expired:
            employee = await uow.employees.get_by_id(offer.employee_id)
            assert employee is not None  # noqa: S101  # FK
            params = _params_for(duty, resource, site, seat.id, search_id=str(search.id), offer_id=str(offer.id))
            await self._notifications.notify(
                uow, kind=e.NotificationKind.OFFER_CLOSED, employee=employee, params=params, now=now
            )

    async def on_search_closed(self, uow: ShiftsUnitOfWork, search_id: UUID) -> None:
        await self.on_search_filled(uow, search_id)

    async def on_seat_assigned(self, uow: ShiftsUnitOfWork, seat_id: UUID, seat_version_id: UUID) -> None:
        seat = await uow.seats.get_by_id(seat_id)
        version = await uow.versions.get_by_id(seat_version_id)
        if seat is None or version is None or seat.current_version_id != version.id or version.employee_id is None:
            return
        duty, resource, site, _ = await self._context(uow, seat)
        employee = await uow.employees.get_by_id(version.employee_id)
        assert employee is not None  # noqa: S101  # FK
        now = utc_now()
        if version.source is not e.VersionSource.TEMPLATE:
            params = _params_for(duty, resource, site, seat.id)
            await self._notifications.notify(
                uow, kind=e.NotificationKind.SEAT_ASSIGNED, employee=employee, params=params, now=now
            )
        await self.schedule_confirmation(uow, seat, version, now)

    async def on_horizon_check(self, uow: ShiftsUnitOfWork, organization_id: UUID) -> int:
        settings = await uow.settings.get_by_id(organization_id)
        if settings is None or not settings.auto_search_enabled:
            return 0
        now = utc_now()
        opened = 0
        for seat, duty in await uow.seats.open_within(
            organization_id, now + timedelta(hours=settings.search_horizon_hours), now
        ):
            locked = await uow.seats.lock(seat.id)
            if locked is None or locked.current_status is not e.SeatStatus.OPEN:  # pragma: no cover  # гонка с бронью
                continue
            search = await self.open_search_if_due(uow, locked, duty, settings, now)
            assert search is not None  # noqa: S101  # место open и внутри горизонта ⇒ поиск открыт
            opened += 1
        return opened

    # ------------------------------------------------------------ командир

    async def start_search(self, uow: ShiftsUnitOfWork, actor: Actor, seat_id: UUID) -> m.Search:
        seat = await uow.seats.lock(seat_id)
        if seat is None:
            raise NotFoundError("seat")
        duty, _, _, settings = await self._context(uow, seat)
        await require_seat_scope(uow, actor, seat, duty)
        if seat.current_status not in (e.SeatStatus.OPEN, e.SeatStatus.ESCALATED):
            raise SeatStateConflictError(
                "поиск запускается из статуса open или escalated", details={"current_status": seat.current_status.value}
            )
        search = await self.open_search_if_due(
            uow, seat, duty, settings, utc_now(), force=True, actor_id=actor.employee_id
        )
        assert search is not None  # noqa: S101  # force=True при open/escalated всегда создаёт поиск
        return search

    async def stop_search(self, uow: ShiftsUnitOfWork, actor: Actor, search_id: UUID) -> m.Search:
        search = await uow.searches.get_by_id(search_id)
        if search is None:
            raise NotFoundError("search")
        seat = await uow.seats.lock(search.seat_id)
        assert seat is not None  # noqa: S101  # FK
        duty = await uow.duties.get_by_id(seat.duty_id)
        assert duty is not None  # noqa: S101  # FK
        await require_seat_scope(uow, actor, seat, duty)
        if search.state is not e.SearchState.ACTIVE:
            raise SeatStateConflictError("поиск уже закрыт", details={"current_status": seat.current_status.value})
        now = utc_now()
        assert seat.current_status is e.SeatStatus.SEARCHING  # noqa: S101  # активный поиск ⇒ место searching (I5)
        await self._engine.transition(
            uow, seat, status=e.SeatStatus.OPEN, source=e.VersionSource.MANUAL, now=now, actor_id=actor.employee_id
        )
        await self._engine.close_search(uow, search, close_reason=e.CloseReason.STOPPED, now=now)
        await uow.session.refresh(search)
        return search

    async def list_searches(
        self, uow: ShiftsUnitOfWork, actor: Actor, *, state: e.SearchState | None, limit: int
    ) -> list[SearchView]:
        if not 1 <= limit <= MAX_PAGE_LIMIT:
            raise DomainValidationError(f"limit вне диапазона 1..{MAX_PAGE_LIMIT}")
        searches = await uow.searches.list_by_org(actor.organization_id, state=state, limit=limit)
        if actor.is_admin:
            return await search_views(uow, searches)
        team_ids = await uow.teams.commanded_by(actor.employee_id)
        resource_ids = set(await uow.resources.ids_of_teams(team_ids))
        people = await subordinate_ids(uow, actor) or set()  # ADR 0021: поиски по местам подчинённых тоже видны
        seat_ids = {s.seat_id for s in searches}
        pairs = await uow.seats.with_duties_by_ids(seat_ids)
        last = await uow.versions.last_employee_of(seat_ids)
        out: list[m.Search] = []
        for search in searches:
            seat, duty = pairs[search.seat_id]
            mine = seat.current_employee_id in people or (
                seat.current_employee_id is None and last.get(seat.id) in people
            )
            if duty.resource_id in resource_ids or mine:
                out.append(search)
        return await search_views(uow, out)

    async def get_search(self, uow: ShiftsUnitOfWork, actor: Actor, search_id: UUID) -> SearchDetailView:
        search = await uow.searches.get_by_id(search_id)
        if search is None:
            raise NotFoundError("search")
        pair = await uow.seats.with_duty(search.seat_id)
        assert pair is not None  # noqa: S101  # FK
        await require_seat_scope(uow, actor, pair[0], pair[1])
        candidates = await uow.candidates.for_search(search.id)
        offers = await uow.offers.for_search(search.id)
        names = await uow.employees.names_of({c.employee_id for c in candidates} | {o.employee_id for o in offers})
        return SearchDetailView((await search_views(uow, [search]))[0], candidates, offers, names)

    # ------------------------------------------------------------ сводка

    async def on_daily_digest(self, uow: ShiftsUnitOfWork, organization_id: UUID, digest_date: date) -> int:
        created = await self._notifications.notify_roles(
            uow,
            kind=e.NotificationKind.DIGEST,
            organization_id=organization_id,
            params={"digest_date": digest_date.isoformat()},
        )
        return len(created)

    async def _commander_of(self, uow: ShiftsUnitOfWork, resource: m.Resource) -> UUID | None:
        if resource.team_id is None:
            return None
        team = await uow.teams.get_by_id(resource.team_id)
        return team.commander_id if team is not None else None
