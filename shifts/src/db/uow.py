"""UnitOfWork сервиса: репозитории как ленивые свойства, outbox — часть транзакции."""

from __future__ import annotations

from sched_services.database import UnitOfWork
from src.db import repositories as r


class ShiftsUnitOfWork(UnitOfWork):
    """Транзакционная граница сервиса с зарегистрированными репозиториями."""

    @property
    def organizations(self) -> r.OrganizationRepository:
        return self.repository(r.OrganizationRepository)

    @property
    def settings(self) -> r.OrganizationSettingsRepository:
        return self.repository(r.OrganizationSettingsRepository)

    @property
    def labor_policies(self) -> r.LaborPolicyRepository:
        return self.repository(r.LaborPolicyRepository)

    @property
    def calendar_norms(self) -> r.CalendarNormRepository:
        return self.repository(r.CalendarNormRepository)

    @property
    def employees(self) -> r.EmployeeRepository:
        return self.repository(r.EmployeeRepository)

    @property
    def channels(self) -> r.EmployeeChannelRepository:
        return self.repository(r.EmployeeChannelRepository)

    @property
    def link_codes(self) -> r.ChannelLinkCodeRepository:
        return self.repository(r.ChannelLinkCodeRepository)

    @property
    def teams(self) -> r.TeamRepository:
        return self.repository(r.TeamRepository)

    @property
    def team_members(self) -> r.TeamMemberRepository:
        return self.repository(r.TeamMemberRepository)

    @property
    def sites(self) -> r.SiteRepository:
        return self.repository(r.SiteRepository)

    @property
    def resources(self) -> r.ResourceRepository:
        return self.repository(r.ResourceRepository)

    @property
    def windows(self) -> r.ShiftWindowRepository:
        return self.repository(r.ShiftWindowRepository)

    @property
    def clearances(self) -> r.ClearanceRepository:
        return self.repository(r.ClearanceRepository)

    @property
    def templates(self) -> r.ScheduleTemplateRepository:
        return self.repository(r.ScheduleTemplateRepository)

    @property
    def assignments(self) -> r.ScheduleAssignmentRepository:
        return self.repository(r.ScheduleAssignmentRepository)

    @property
    def schedule_exceptions(self) -> r.ScheduleExceptionRepository:
        return self.repository(r.ScheduleExceptionRepository)

    @property
    def duties(self) -> r.DutyRepository:
        return self.repository(r.DutyRepository)

    @property
    def seats(self) -> r.SeatRepository:
        return self.repository(r.SeatRepository)

    @property
    def versions(self) -> r.SeatVersionRepository:
        return self.repository(r.SeatVersionRepository)

    @property
    def absences(self) -> r.AbsenceRepository:
        return self.repository(r.AbsenceRepository)

    @property
    def searches(self) -> r.SearchRepository:
        return self.repository(r.SearchRepository)

    @property
    def candidates(self) -> r.SearchCandidateRepository:
        return self.repository(r.SearchCandidateRepository)

    @property
    def offers(self) -> r.OfferRepository:
        return self.repository(r.OfferRepository)

    @property
    def confirmations(self) -> r.ConfirmationRepository:
        return self.repository(r.ConfirmationRepository)

    @property
    def notifications(self) -> r.NotificationRepository:
        return self.repository(r.NotificationRepository)

    @property
    def calls(self) -> r.CallRepository:
        return self.repository(r.CallRepository)

    @property
    def outbox(self) -> r.OutboxRepository:
        return self.repository(r.OutboxRepository)

    @property
    def webhook_events(self) -> r.WebhookEventRepository:
        return self.repository(r.WebhookEventRepository)

    @property
    def audit(self) -> r.AuditRecordRepository:
        return self.repository(r.AuditRecordRepository)

    @property
    def workloads(self) -> r.EmployeeWorkloadRepository:
        return self.repository(r.EmployeeWorkloadRepository)
