"""Репозитории сервиса: CRUD от BaseRepository плюс выборки домена в select-стиле 2.0."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from sched_services.database import BaseRepository
from src.db import dto, enums as e, models as m

NON_TERMINAL = (
    e.SeatStatus.PLANNED,
    e.SeatStatus.CONFIRMED,
    e.SeatStatus.OPEN,
    e.SeatStatus.SEARCHING,
    e.SeatStatus.ESCALATED,
)
OCCUPIED = (e.SeatStatus.PLANNED, e.SeatStatus.CONFIRMED)
OPEN_STATUSES = (e.SeatStatus.OPEN, e.SeatStatus.SEARCHING, e.SeatStatus.ESCALATED)


class OrganizationRepository(BaseRepository[m.Organization, dto.CreateOrganizationDTO, dto.UpdateOrganizationDTO]):
    model = m.Organization

    async def list_active(self) -> list[m.Organization]:
        stmt = select(m.Organization).where(m.Organization.status == e.OrganizationStatus.ACTIVE)
        return list((await self._session.execute(stmt)).scalars().all())


class OrganizationSettingsRepository(
    BaseRepository[m.OrganizationSettings, dto.CreateOrganizationSettingsDTO, dto.UpdateOrganizationSettingsDTO]
):
    model = m.OrganizationSettings


class LaborPolicyRepository(BaseRepository[m.LaborPolicy, dto.CreateLaborPolicyDTO, dto.UpdateLaborPolicyDTO]):
    model = m.LaborPolicy


class CalendarNormRepository(BaseRepository[m.CalendarNorm, dto.CreateCalendarNormDTO, dto.UpdateCalendarNormDTO]):
    model = m.CalendarNorm

    async def norm_minutes(self, country: str, year: int, months: list[int]) -> int | None:
        """Сумма нормы за месяцы; None — производственный календарь за них не загружен (ADR 0020)."""
        stmt = select(func.sum(m.CalendarNorm.norm_minutes)).where(
            m.CalendarNorm.country == country, m.CalendarNorm.year == year, m.CalendarNorm.month.in_(months)
        )
        value = (await self._session.execute(stmt)).scalar_one()
        return int(value) if value is not None else None

    async def upsert(self, item: dto.CreateCalendarNormDTO) -> None:
        stmt = pg_insert(m.CalendarNorm).values(**item.model_dump())
        stmt = stmt.on_conflict_do_update(
            index_elements=["country", "year", "month"], set_={"norm_minutes": item.norm_minutes}
        )
        await self._session.execute(stmt)


class EmployeeRepository(BaseRepository[m.Employee, dto.CreateEmployeeDTO, dto.UpdateEmployeeDTO]):
    model = m.Employee

    async def get_in_org(self, organization_id: UUID, employee_id: UUID) -> m.Employee | None:
        return await self.find_one(id=employee_id, organization_id=organization_id)

    async def with_login(self, organization_id: UUID) -> list[m.Employee]:
        stmt = select(m.Employee).where(
            m.Employee.organization_id == organization_id, m.Employee.idp_subject.is_not(None)
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def by_idp_subject(self, subject: str) -> m.Employee | None:
        return await self.find_one(idp_subject=subject)

    async def names_of(self, ids: set[UUID]) -> dict[UUID, str]:
        """Имена по идентификаторам одной выборкой — для мест, кандидатов и сводок (ADR 0016)."""
        if not ids:
            return {}
        stmt = select(m.Employee.id, m.Employee.full_name).where(m.Employee.id.in_(ids))
        return {row[0]: row[1] for row in (await self._session.execute(stmt)).all()}

    async def lock(self, employee_id: UUID) -> m.Employee | None:
        stmt = select(m.Employee).where(m.Employee.id == employee_id).with_for_update()
        return (await self._session.execute(stmt)).scalars().first()

    async def list_page(
        self,
        organization_id: UUID,
        *,
        role: e.EmployeeRole | None,
        status: e.EmployeeStatus | None,
        after: UUID | None,
        limit: int,
    ) -> list[m.Employee]:
        stmt = select(m.Employee).where(m.Employee.organization_id == organization_id)
        if role is not None:
            stmt = stmt.where(m.Employee.role == role)
        if status is not None:
            stmt = stmt.where(m.Employee.status == status)
        if after is not None:
            stmt = stmt.where(m.Employee.id > after)
        stmt = stmt.order_by(m.Employee.id).limit(limit)
        return list((await self._session.execute(stmt)).scalars().all())

    async def schedulable_active(self, organization_id: UUID) -> list[m.Employee]:
        stmt = select(m.Employee).where(
            m.Employee.organization_id == organization_id,
            m.Employee.status == e.EmployeeStatus.ACTIVE,
            m.Employee.is_schedulable.is_(True),
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def with_roles(self, organization_id: UUID, roles: tuple[e.EmployeeRole, ...]) -> list[m.Employee]:
        stmt = select(m.Employee).where(
            m.Employee.organization_id == organization_id,
            m.Employee.role.in_(roles),
            m.Employee.status == e.EmployeeStatus.ACTIVE,
        )
        return list((await self._session.execute(stmt)).scalars().all())


class EmployeeChannelRepository(
    BaseRepository[m.EmployeeChannel, dto.CreateEmployeeChannelDTO, dto.UpdateEmployeeChannelDTO]
):
    model = m.EmployeeChannel

    async def active_for(self, employee_id: UUID) -> list[m.EmployeeChannel]:
        stmt = (
            select(m.EmployeeChannel)
            .where(m.EmployeeChannel.employee_id == employee_id, m.EmployeeChannel.is_active.is_(True))
            .order_by(m.EmployeeChannel.priority, m.EmployeeChannel.created_at)
        )
        return list((await self._session.execute(stmt)).scalars().all())


class ChannelLinkCodeRepository(
    BaseRepository[m.ChannelLinkCode, dto.CreateChannelLinkCodeDTO, dto.UpdateChannelLinkCodeDTO]
):
    model = m.ChannelLinkCode

    async def active_by_code(self, code: str, now: datetime) -> m.ChannelLinkCode | None:
        stmt = select(m.ChannelLinkCode).where(
            m.ChannelLinkCode.code == code, m.ChannelLinkCode.used_at.is_(None), m.ChannelLinkCode.expires_at > now
        )
        return (await self._session.execute(stmt)).scalars().first()


class TeamRepository(BaseRepository[m.Team, dto.CreateTeamDTO, dto.UpdateTeamDTO]):
    model = m.Team

    async def list_by_org(self, organization_id: UUID) -> list[m.Team]:
        stmt = select(m.Team).where(m.Team.organization_id == organization_id).order_by(m.Team.name)
        return list((await self._session.execute(stmt)).scalars().all())

    async def commanded_by(self, employee_id: UUID) -> list[UUID]:
        stmt = select(m.Team.id).where(m.Team.commander_id == employee_id, m.Team.is_active.is_(True))
        return list((await self._session.execute(stmt)).scalars().all())


class TeamMemberRepository(BaseRepository[m.TeamMember, dto.CreateTeamMemberDTO, dto.UpdateTeamMemberDTO]):
    model = m.TeamMember

    async def active_membership(self, employee_id: UUID) -> m.TeamMember | None:
        stmt = select(m.TeamMember).where(m.TeamMember.employee_id == employee_id, m.TeamMember.left_at.is_(None))
        return (await self._session.execute(stmt)).scalars().first()

    async def members_of(self, team_id: UUID) -> list[m.TeamMember]:
        stmt = select(m.TeamMember).where(m.TeamMember.team_id == team_id, m.TeamMember.left_at.is_(None))
        return list((await self._session.execute(stmt)).scalars().all())

    async def team_of(self, employee_id: UUID) -> UUID | None:
        membership = await self.active_membership(employee_id)
        return membership.team_id if membership else None


class SiteRepository(BaseRepository[m.Site, dto.CreateSiteDTO, dto.UpdateSiteDTO]):
    async def by_ids(self, ids: set[UUID]) -> list[m.Site]:
        if not ids:
            return []
        return list((await self._session.execute(select(m.Site).where(m.Site.id.in_(ids)))).scalars().all())

    model = m.Site

    async def list_by_org(self, organization_id: UUID) -> list[m.Site]:
        stmt = select(m.Site).where(m.Site.organization_id == organization_id).order_by(m.Site.name)
        return list((await self._session.execute(stmt)).scalars().all())


class ResourceRepository(BaseRepository[m.Resource, dto.CreateResourceDTO, dto.UpdateResourceDTO]):
    async def by_ids(self, ids: set[UUID]) -> list[m.Resource]:
        if not ids:
            return []
        return list((await self._session.execute(select(m.Resource).where(m.Resource.id.in_(ids)))).scalars().all())

    model = m.Resource

    async def list_by_org(self, organization_id: UUID, *, site_id: UUID | None = None) -> list[m.Resource]:
        stmt = select(m.Resource).where(m.Resource.organization_id == organization_id)
        if site_id is not None:
            stmt = stmt.where(m.Resource.site_id == site_id)
        return list((await self._session.execute(stmt.order_by(m.Resource.name))).scalars().all())

    async def ids_of_teams(self, team_ids: list[UUID]) -> list[UUID]:
        if not team_ids:
            return []
        stmt = select(m.Resource.id).where(m.Resource.team_id.in_(team_ids))
        return list((await self._session.execute(stmt)).scalars().all())

    async def by_site_for_employee_seats(self, site_id: UUID) -> list[UUID]:
        stmt = select(m.Resource.id).where(m.Resource.site_id == site_id)
        return list((await self._session.execute(stmt)).scalars().all())


class ShiftWindowRepository(BaseRepository[m.ShiftWindow, dto.CreateShiftWindowDTO, dto.UpdateShiftWindowDTO]):
    model = m.ShiftWindow

    async def active_for(self, resource_id: UUID) -> list[m.ShiftWindow]:
        stmt = select(m.ShiftWindow).where(m.ShiftWindow.resource_id == resource_id, m.ShiftWindow.is_active.is_(True))
        return list((await self._session.execute(stmt.order_by(m.ShiftWindow.code))).scalars().all())

    async def catalog(self, organization_id: UUID) -> list[tuple[m.ShiftWindow, str, str]]:
        """Активные окна организации с именами ресурса и объекта — каталог для конструктора графика (ADR 0024)."""
        stmt = (
            select(m.ShiftWindow, m.Resource.name, m.Site.name)
            .join(m.Resource, m.Resource.id == m.ShiftWindow.resource_id)
            .join(m.Site, m.Site.id == m.Resource.site_id)
            .where(
                m.ShiftWindow.organization_id == organization_id,
                m.ShiftWindow.is_active.is_(True),
                m.Resource.is_active.is_(True),
            )
            .order_by(m.Site.name, m.Resource.name, m.ShiftWindow.code)
        )
        return [(row[0], row[1], row[2]) for row in (await self._session.execute(stmt)).all()]


class ClearanceRepository(BaseRepository[m.Clearance, dto.CreateClearanceDTO, dto.UpdateClearanceDTO]):
    model = m.Clearance

    async def active(self, employee_id: UUID, site_id: UUID, on: date) -> m.Clearance | None:
        stmt = select(m.Clearance).where(
            m.Clearance.employee_id == employee_id,
            m.Clearance.site_id == site_id,
            m.Clearance.revoked_at.is_(None),
            m.Clearance.granted_at <= on,
            or_(m.Clearance.expires_at.is_(None), m.Clearance.expires_at >= on),
        )
        return (await self._session.execute(stmt)).scalars().first()

    async def active_for_employee(self, employee_id: UUID) -> list[m.Clearance]:
        stmt = select(m.Clearance).where(m.Clearance.employee_id == employee_id, m.Clearance.revoked_at.is_(None))
        return list((await self._session.execute(stmt)).scalars().all())


class ScheduleTemplateRepository(
    BaseRepository[m.ScheduleTemplate, dto.CreateScheduleTemplateDTO, dto.UpdateScheduleTemplateDTO]
):
    model = m.ScheduleTemplate

    async def list_by_org(self, organization_id: UUID) -> list[m.ScheduleTemplate]:
        stmt = select(m.ScheduleTemplate).where(m.ScheduleTemplate.organization_id == organization_id)
        return list((await self._session.execute(stmt.order_by(m.ScheduleTemplate.name))).scalars().all())


class ScheduleAssignmentRepository(
    BaseRepository[m.ScheduleAssignment, dto.CreateScheduleAssignmentDTO, dto.UpdateScheduleAssignmentDTO]
):
    model = m.ScheduleAssignment

    async def active_in_range(self, organization_id: UUID, start: date, end: date) -> list[m.ScheduleAssignment]:
        stmt = select(m.ScheduleAssignment).where(
            m.ScheduleAssignment.organization_id == organization_id,
            m.ScheduleAssignment.valid_from <= end,
            or_(m.ScheduleAssignment.valid_to.is_(None), m.ScheduleAssignment.valid_to >= start),
        )
        return list((await self._session.execute(stmt.order_by(m.ScheduleAssignment.created_at))).scalars().all())

    async def list_by_org(self, organization_id: UUID) -> list[m.ScheduleAssignment]:
        stmt = select(m.ScheduleAssignment).where(m.ScheduleAssignment.organization_id == organization_id)
        return list((await self._session.execute(stmt.order_by(m.ScheduleAssignment.created_at))).scalars().all())


class ScheduleExceptionRepository(
    BaseRepository[m.ScheduleException, dto.CreateScheduleExceptionDTO, dto.UpdateScheduleExceptionDTO]
):
    model = m.ScheduleException

    async def find_day(self, assignment_id: UUID, day: date) -> m.ScheduleException | None:
        stmt = select(m.ScheduleException).where(
            m.ScheduleException.assignment_id == assignment_id, m.ScheduleException.day == day
        )
        return (await self._session.execute(stmt)).scalars().first()

    async def in_range(self, assignment_ids: list[UUID], start: date, end: date) -> list[m.ScheduleException]:
        if not assignment_ids:
            return []
        stmt = select(m.ScheduleException).where(
            m.ScheduleException.assignment_id.in_(assignment_ids),
            m.ScheduleException.day >= start,
            m.ScheduleException.day <= end,
        )
        return list((await self._session.execute(stmt.order_by(m.ScheduleException.day))).scalars().all())


class DutyRepository(BaseRepository[m.Duty, dto.CreateDutyDTO, dto.UpdateDutyDTO]):
    model = m.Duty

    async def find(self, resource_id: UUID, duty_date: date, window_code: str) -> m.Duty | None:
        return await self.find_one(resource_id=resource_id, duty_date=duty_date, window_code=window_code)


class SeatRepository(BaseRepository[m.Seat, dto.CreateSeatDTO, dto.UpdateSeatDTO]):
    model = m.Seat

    async def lock(self, seat_id: UUID) -> m.Seat | None:
        stmt = select(m.Seat).where(m.Seat.id == seat_id).with_for_update()
        return (await self._session.execute(stmt)).scalars().first()

    async def by_duty(self, duty_id: UUID) -> list[m.Seat]:
        stmt = select(m.Seat).where(m.Seat.duty_id == duty_id).order_by(m.Seat.position)
        return list((await self._session.execute(stmt)).scalars().all())

    async def vacant_future_on_site(self, site_id: UUID, now: datetime) -> list[tuple[m.Seat, m.Duty]]:
        """Свободные будущие места на ресурсах объекта — кандидаты на возврат после повторной выдачи допуска (ADR 0019)."""
        stmt = (
            select(m.Seat, m.Duty)
            .join(m.Duty, m.Duty.id == m.Seat.duty_id)
            .join(m.Resource, m.Resource.id == m.Duty.resource_id)
            .where(
                m.Resource.site_id == site_id,
                m.Seat.current_employee_id.is_(None),
                m.Seat.current_status.in_(OPEN_STATUSES),
                m.Duty.starts_at > now,
            )
            .order_by(m.Duty.starts_at, m.Seat.position)
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], row[1]) for row in rows]

    async def with_duties_by_ids(self, seat_ids: set[UUID]) -> dict[UUID, tuple[m.Seat, m.Duty]]:
        """Места с нарядами по идентификаторам одной выборкой — для сводки поисков (ADR 0017)."""
        stmt = select(m.Seat, m.Duty).join(m.Duty, m.Duty.id == m.Seat.duty_id).where(m.Seat.id.in_(seat_ids))
        return {row[0].id: (row[0], row[1]) for row in (await self._session.execute(stmt)).all()}

    async def with_duty(self, seat_id: UUID) -> tuple[m.Seat, m.Duty] | None:
        stmt = select(m.Seat, m.Duty).join(m.Duty, m.Duty.id == m.Seat.duty_id).where(m.Seat.id == seat_id)
        row = (await self._session.execute(stmt)).first()
        return (row[0], row[1]) if row else None

    async def seats_with_duties(
        self,
        organization_id: UUID,
        *,
        start: datetime,
        end: datetime,
        statuses: tuple[e.SeatStatus, ...] | None = None,
        employee_id: UUID | None = None,
        employee_ids: list[UUID] | None = None,
        resource_ids: list[UUID] | None = None,
    ) -> list[tuple[m.Seat, m.Duty]]:
        stmt = (
            select(m.Seat, m.Duty)
            .join(m.Duty, m.Duty.id == m.Seat.duty_id)
            .where(m.Seat.organization_id == organization_id, m.Duty.starts_at >= start, m.Duty.starts_at < end)
        )
        if statuses is not None:
            stmt = stmt.where(m.Seat.current_status.in_(statuses))
        if employee_id is not None:
            stmt = stmt.where(m.Seat.current_employee_id == employee_id)
        if employee_ids is not None:  # ADR 0021: места подчинённых командира на любых постах
            stmt = stmt.where(m.Seat.current_employee_id.in_(employee_ids))
        if resource_ids is not None:
            stmt = stmt.where(m.Duty.resource_id.in_(resource_ids))
        rows = (await self._session.execute(stmt.order_by(m.Duty.starts_at, m.Seat.position))).all()
        return [(row[0], row[1]) for row in rows]

    async def future_of_employee(self, employee_id: UUID, after: datetime) -> list[tuple[m.Seat, m.Duty]]:
        stmt = (
            select(m.Seat, m.Duty)
            .join(m.Duty, m.Duty.id == m.Seat.duty_id)
            .where(
                m.Seat.current_employee_id == employee_id,
                m.Seat.current_status.in_(OCCUPIED),
                m.Duty.starts_at > after,
            )
        )
        rows = (await self._session.execute(stmt.order_by(m.Duty.starts_at))).all()
        return [(row[0], row[1]) for row in rows]

    async def occupied_windows(
        self, employee_id: UUID, start: datetime, end: datetime, *, exclude_seat_id: UUID | None = None
    ) -> list[tuple[UUID, datetime, datetime]]:
        """Нетерминальные места сотрудника, пересекающие или соседствующие с окном [start, end)."""
        stmt = (
            select(m.Seat.id, m.Duty.starts_at, m.Duty.ends_at)
            .join(m.Duty, m.Duty.id == m.Seat.duty_id)
            .where(
                m.Seat.current_employee_id == employee_id,
                m.Seat.current_status.in_(NON_TERMINAL),
                m.Duty.ends_at >= start,
                m.Duty.starts_at <= end,
            )
        )
        if exclude_seat_id is not None:
            stmt = stmt.where(m.Seat.id != exclude_seat_id)
        return [(row[0], row[1], row[2]) for row in (await self._session.execute(stmt)).all()]

    async def open_within(self, organization_id: UUID, until: datetime, now: datetime) -> list[tuple[m.Seat, m.Duty]]:
        stmt = (
            select(m.Seat, m.Duty)
            .join(m.Duty, m.Duty.id == m.Seat.duty_id)
            .where(
                m.Seat.organization_id == organization_id,
                m.Seat.current_status == e.SeatStatus.OPEN,
                m.Duty.starts_at <= until,
                m.Duty.ends_at > now,
            )
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], row[1]) for row in rows]

    async def auto_complete_candidates(self, organization_id: UUID, ended_before: datetime) -> list[m.Seat]:
        stmt = (
            select(m.Seat)
            .join(m.Duty, m.Duty.id == m.Seat.duty_id)
            .where(
                m.Seat.organization_id == organization_id,
                m.Seat.current_status.in_(OCCUPIED),
                m.Duty.ends_at <= ended_before,
            )
        )
        return list((await self._session.execute(stmt)).scalars().all())


class SeatVersionRepository(BaseRepository[m.SeatVersion, dto.CreateSeatVersionDTO, dto.NoUpdateDTO]):
    model = m.SeatVersion

    async def history(self, seat_id: UUID) -> list[m.SeatVersion]:
        stmt = select(m.SeatVersion).where(m.SeatVersion.seat_id == seat_id).order_by(m.SeatVersion.version_no)
        return list((await self._session.execute(stmt)).scalars().all())

    async def seats_with_prior_employee(self, seat_ids: set[UUID]) -> set[UUID]:
        """Места, у которых была версия с сотрудником: открытое такое место — внеплановая смена."""
        if not seat_ids:
            return set()
        stmt = (
            select(m.SeatVersion.seat_id)
            .where(m.SeatVersion.seat_id.in_(seat_ids), m.SeatVersion.employee_id.is_not(None))
            .distinct()
        )
        return set((await self._session.execute(stmt)).scalars().all())

    async def last_employee_of(self, seat_ids: set[UUID]) -> dict[UUID, UUID]:
        """Последний сотрудник каждого места по версиям: кого заменяет открытое место (ADR 0017)."""
        stmt = (
            select(m.SeatVersion.seat_id, m.SeatVersion.employee_id)
            .where(m.SeatVersion.seat_id.in_(seat_ids), m.SeatVersion.employee_id.is_not(None))
            .order_by(m.SeatVersion.seat_id, m.SeatVersion.version_no.desc())
            .distinct(m.SeatVersion.seat_id)
        )
        return {row[0]: row[1] for row in (await self._session.execute(stmt)).all()}

    async def prior_employee_of(self, seat_ids: set[UUID]) -> dict[UUID, UUID]:
        """Кого заменяют: последний сотрудник места, отличный от текущего (у свободного места — последний вообще)."""
        stmt = (
            select(m.SeatVersion.seat_id, m.SeatVersion.employee_id)
            .join(m.Seat, m.Seat.id == m.SeatVersion.seat_id)
            .where(
                m.SeatVersion.seat_id.in_(seat_ids),
                m.SeatVersion.employee_id.is_not(None),
                or_(m.Seat.current_employee_id.is_(None), m.SeatVersion.employee_id != m.Seat.current_employee_id),
            )
            .order_by(m.SeatVersion.seat_id, m.SeatVersion.version_no.desc())
            .distinct(m.SeatVersion.seat_id)
        )
        return {row[0]: row[1] for row in (await self._session.execute(stmt)).all()}

    async def paid_minutes_for(self, employee_id: UUID, start: datetime, end: datetime) -> tuple[int, int]:
        """(оплачиваемые минуты, число выходов сверх графика) по текущим версиям мест сотрудника в окне."""
        stmt = (
            select(
                m.Duty.starts_at,
                m.Duty.ends_at,
                m.Duty.paid_minutes,
                m.SeatVersion.source,
                m.SeatVersion.effective_from,
            )
            .join(m.Seat, m.Seat.current_version_id == m.SeatVersion.id)
            .join(m.Duty, m.Duty.id == m.Seat.duty_id)
            .where(
                m.SeatVersion.employee_id == employee_id,
                m.Seat.current_status.in_((*OCCUPIED, e.SeatStatus.COMPLETED)),
                m.Duty.starts_at >= start,
                m.Duty.starts_at < end,
            )
        )
        minutes = 0
        extra = 0
        for starts_at, ends_at, paid, source, effective_from in (await self._session.execute(stmt)).all():
            if effective_from is not None and effective_from > starts_at:
                total = (ends_at - starts_at).total_seconds() / 60
                minutes += int(paid * max(0.0, (ends_at - effective_from).total_seconds() / 60) / total)
            else:
                minutes += paid
            if source in (e.VersionSource.BOOKING, e.VersionSource.OUTREACH, e.VersionSource.MANUAL):
                extra += 1
        return minutes, extra


class AbsenceRepository(BaseRepository[m.Absence, dto.CreateAbsenceDTO, dto.NoUpdateDTO]):
    model = m.Absence

    async def in_range(self, organization_id: UUID, start: datetime, end: datetime) -> list[m.Absence]:
        stmt = select(m.Absence).where(
            m.Absence.organization_id == organization_id, m.Absence.reported_at >= start, m.Absence.reported_at < end
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def vacant_seats_of(
        self, organization_id: UUID, employee_id: UUID, *, start: datetime, end: datetime
    ) -> list[tuple[m.Seat, m.Duty, m.Absence]]:
        """Места, от которых сотрудник отказался (или отмечен невыход) и которые всё ещё свободны (ADR 0015).

        На место — запись невыхода последней версии; место, занятое другим сотрудником, в выборку не попадает.
        """
        stmt = (
            select(m.Seat, m.Duty, m.Absence)
            .select_from(m.Absence)
            .join(m.Seat, m.Seat.id == m.Absence.seat_id)
            .join(m.Duty, m.Duty.id == m.Seat.duty_id)
            .join(m.SeatVersion, m.SeatVersion.id == m.Absence.seat_version_id)
            .where(
                m.Absence.organization_id == organization_id,
                m.Absence.employee_id == employee_id,
                m.Seat.current_employee_id.is_(None),
                m.Seat.current_status.in_(OPEN_STATUSES),
                m.Duty.starts_at >= start,
                m.Duty.starts_at < end,
            )
            .order_by(m.Duty.starts_at, m.Seat.position, m.SeatVersion.version_no.desc())
        )
        out: list[tuple[m.Seat, m.Duty, m.Absence]] = []
        seen: set[UUID] = set()
        for seat, duty, absence in (await self._session.execute(stmt)).all():
            if seat.id in seen:
                continue
            seen.add(seat.id)
            out.append((seat, duty, absence))
        return out


class SearchRepository(BaseRepository[m.Search, dto.CreateSearchDTO, dto.UpdateSearchDTO]):
    model = m.Search

    async def active_for_seat(self, seat_id: UUID) -> m.Search | None:
        return await self.find_one(seat_id=seat_id, state=e.SearchState.ACTIVE)

    async def active_for_seats(self, seat_ids: set[UUID]) -> dict[UUID, UUID]:
        """Активный поиск по каждому месту (ADR 0020: закрытый поиск ведёт к текущему)."""
        stmt = select(m.Search.seat_id, m.Search.id).where(
            m.Search.seat_id.in_(seat_ids), m.Search.state == e.SearchState.ACTIVE
        )
        return {row[0]: row[1] for row in (await self._session.execute(stmt)).all()}

    async def iterations(self, seat_ids: set[UUID]) -> dict[UUID, int]:
        """Порядковый номер поиска по месту: первый — 1 (ADR 0020)."""
        number = func.row_number().over(
            partition_by=m.Search.seat_id, order_by=(m.Search.opened_at, m.Search.created_at, m.Search.id)
        )
        stmt = select(m.Search.id, number).where(m.Search.seat_id.in_(seat_ids))
        return {row[0]: int(row[1]) for row in (await self._session.execute(stmt)).all()}

    async def list_by_org(self, organization_id: UUID, *, state: e.SearchState | None, limit: int) -> list[m.Search]:
        stmt = select(m.Search).where(m.Search.organization_id == organization_id)
        if state is not None:
            stmt = stmt.where(m.Search.state == state)
        return list(
            (await self._session.execute(stmt.order_by(m.Search.opened_at.desc()).limit(limit))).scalars().all()
        )

    async def opened_in_range(self, organization_id: UUID, start: datetime, end: datetime) -> list[m.Search]:
        """Поиски, открытые в окне, вместе с ещё активными — сводка считает и их."""
        stmt = select(m.Search).where(
            m.Search.organization_id == organization_id, m.Search.opened_at >= start, m.Search.opened_at < end
        )
        return list((await self._session.execute(stmt)).scalars().all())


class SearchCandidateRepository(BaseRepository[m.SearchCandidate, dto.CreateSearchCandidateDTO, dto.NoUpdateDTO]):
    model = m.SearchCandidate

    async def for_search(self, search_id: UUID) -> list[m.SearchCandidate]:
        stmt = select(m.SearchCandidate).where(m.SearchCandidate.search_id == search_id)
        return list((await self._session.execute(stmt.order_by(m.SearchCandidate.rank.nulls_last()))).scalars().all())

    async def count_by_search(self, search_ids: set[UUID]) -> dict[UUID, tuple[int, int, int]]:
        """Кандидаты по поискам одной выборкой: подходят, с предупреждениями, исключены (ADR 0020)."""
        ranked = m.SearchCandidate.rank.is_not(None)
        warned = func.cardinality(m.SearchCandidate.warnings) > 0
        stmt = (
            select(
                m.SearchCandidate.search_id,
                func.count().filter(ranked, ~warned),
                func.count().filter(ranked, warned),
                func.count().filter(m.SearchCandidate.rank.is_(None)),
            )
            .where(m.SearchCandidate.search_id.in_(search_ids))
            .group_by(m.SearchCandidate.search_id)
        )
        return {row[0]: (int(row[1]), int(row[2]), int(row[3])) for row in (await self._session.execute(stmt)).all()}


class OfferRepository(BaseRepository[m.Offer, dto.CreateOfferDTO, dto.UpdateOfferDTO]):
    model = m.Offer

    async def for_search(self, search_id: UUID) -> list[m.Offer]:
        stmt = select(m.Offer).where(m.Offer.search_id == search_id).order_by(m.Offer.created_at)
        return list((await self._session.execute(stmt)).scalars().all())

    async def expire_unanswered(self, search_id: UUID, now: datetime) -> list[m.Offer]:
        stmt = select(m.Offer).where(m.Offer.search_id == search_id, m.Offer.answer.is_(None))
        offers = list((await self._session.execute(stmt)).scalars().all())
        for offer in offers:
            offer.answer = e.OfferAnswer.EXPIRED
            offer.answered_at = now
        await self._session.flush()
        return offers


class ConfirmationRepository(BaseRepository[m.Confirmation, dto.CreateConfirmationDTO, dto.UpdateConfirmationDTO]):
    model = m.Confirmation

    async def for_version(self, seat_version_id: UUID) -> list[m.Confirmation]:
        stmt = select(m.Confirmation).where(m.Confirmation.seat_version_id == seat_version_id)
        return list((await self._session.execute(stmt.order_by(m.Confirmation.attempt_no))).scalars().all())

    async def open_for_version(self, seat_version_id: UUID) -> list[m.Confirmation]:
        stmt = select(m.Confirmation).where(
            m.Confirmation.seat_version_id == seat_version_id, m.Confirmation.answer.is_(None)
        )
        return list((await self._session.execute(stmt)).scalars().all())


class NotificationRepository(BaseRepository[m.Notification, dto.CreateNotificationDTO, dto.UpdateNotificationDTO]):
    model = m.Notification

    async def feed(self, employee_id: UUID, *, unread_only: bool, limit: int) -> list[m.Notification]:
        stmt = select(m.Notification).where(
            m.Notification.employee_id == employee_id, m.Notification.channel == e.DeliveryChannel.INAPP
        )
        if unread_only:
            stmt = stmt.where(m.Notification.read_at.is_(None))
        return list(
            (await self._session.execute(stmt.order_by(m.Notification.created_at.desc()).limit(limit))).scalars().all()
        )

    async def mark_delivered(self, ids: list[UUID], now: datetime) -> None:
        if not ids:
            return
        stmt = (
            update(m.Notification)
            .where(m.Notification.id.in_(ids), m.Notification.delivered_at.is_(None))
            .values(delivered_at=now, status=e.NotificationStatus.DELIVERED)
        )
        await self._session.execute(stmt)

    async def cancel_queued_for_search(self, search_id: UUID) -> int:
        stmt = (
            update(m.Notification)
            .where(
                m.Notification.status == e.NotificationStatus.QUEUED,
                m.Notification.template_params["search_id"].astext == str(search_id),
            )
            .values(status=e.NotificationStatus.CANCELLED)
        )
        result = await self._session.execute(stmt)
        return int(getattr(result, "rowcount", 0) or 0)


class CallRepository(BaseRepository[m.Call, dto.CreateCallDTO, dto.UpdateCallDTO]):
    model = m.Call


class OutboxRepository(BaseRepository[m.OutboxEvent, dto.CreateOutboxEventDTO, dto.UpdateOutboxEventDTO]):
    model = m.OutboxEvent

    async def add(
        self,
        event_type: str,
        aggregate_type: str,
        aggregate_id: UUID,
        payload: dict[str, Any],
        *,
        organization_id: UUID | None,
        available_at: datetime | None = None,
    ) -> m.OutboxEvent:
        values: dict[str, Any] = {
            "event_type": event_type,
            "aggregate_type": aggregate_type,
            "aggregate_id": aggregate_id,
            "payload": payload,
            "organization_id": organization_id,
        }
        if available_at is not None:
            values["available_at"] = available_at
        event = m.OutboxEvent(**values)
        self._session.add(event)
        await self._session.flush()
        return event

    async def claim(self, *, limit: int, lease: timedelta, now: datetime, max_attempts: int) -> list[m.OutboxEvent]:
        """FOR UPDATE SKIP LOCKED: две реплики worker делят очередь без координации."""
        stmt = (
            select(m.OutboxEvent)
            .where(
                m.OutboxEvent.processed_at.is_(None),
                m.OutboxEvent.available_at <= now,
                m.OutboxEvent.attempts < max_attempts,
                or_(m.OutboxEvent.locked_until.is_(None), m.OutboxEvent.locked_until < now),
            )
            .order_by(m.OutboxEvent.available_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        events = list((await self._session.execute(stmt)).scalars().all())
        for event in events:
            event.locked_until = now + lease
        await self._session.flush()
        return events

    async def pending_stats(self, now: datetime) -> tuple[int, float]:
        stmt = select(func.count(), func.min(m.OutboxEvent.available_at)).where(
            m.OutboxEvent.processed_at.is_(None), m.OutboxEvent.available_at <= now
        )
        count, oldest = (await self._session.execute(stmt)).one()
        age = (now - oldest).total_seconds() if oldest is not None else 0.0
        return int(count), max(0.0, age)

    async def delete_processed_before(self, threshold: datetime) -> int:
        stmt = select(m.OutboxEvent).where(
            m.OutboxEvent.processed_at.is_not(None), m.OutboxEvent.processed_at < threshold
        )
        rows = list((await self._session.execute(stmt)).scalars().all())
        for row in rows:
            await self._session.delete(row)
        await self._session.flush()
        return len(rows)

    async def redrive_dead(self, max_attempts: int) -> int:
        stmt = (
            update(m.OutboxEvent)
            .where(m.OutboxEvent.processed_at.is_(None), m.OutboxEvent.attempts >= max_attempts)
            .values(attempts=0, last_error=None, locked_until=None)
        )
        result = await self._session.execute(stmt)
        return int(getattr(result, "rowcount", 0) or 0)

    async def dead_count(self, max_attempts: int) -> int:
        stmt = select(func.count()).where(m.OutboxEvent.processed_at.is_(None), m.OutboxEvent.attempts >= max_attempts)
        return int((await self._session.execute(stmt)).scalar_one())


class WebhookEventRepository(BaseRepository[m.WebhookEvent, dto.CreateWebhookEventDTO, dto.UpdateWebhookEventDTO]):
    model = m.WebhookEvent

    async def register(self, provider: str, provider_event_id: str) -> bool:
        """True — событие новое; False — дубликат (ON CONFLICT DO NOTHING)."""
        stmt = (
            pg_insert(m.WebhookEvent)
            .values(provider=provider, provider_event_id=provider_event_id)
            .on_conflict_do_nothing(index_elements=["provider", "provider_event_id"])
        )
        result = await self._session.execute(stmt)
        return int(getattr(result, "rowcount", 0) or 0) == 1


class AuditRecordRepository(BaseRepository[m.AuditRecord, dto.CreateAuditRecordDTO, dto.NoUpdateDTO]):
    model = m.AuditRecord


class EmployeeWorkloadRepository(
    BaseRepository[m.EmployeeWorkload, dto.CreateEmployeeWorkloadDTO, dto.UpdateEmployeeWorkloadDTO]
):
    model = m.EmployeeWorkload

    async def for_employees(self, employee_ids: list[UUID]) -> dict[UUID, m.EmployeeWorkload]:
        if not employee_ids:
            return {}
        stmt = select(m.EmployeeWorkload).where(m.EmployeeWorkload.employee_id.in_(employee_ids))
        return {row.employee_id: row for row in (await self._session.execute(stmt)).scalars().all()}
