"""DTO репозиториев: внутренний контракт записи. Границы пользовательского ввода — в src/schemas."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from src.db import enums as e


class _DTO(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# организации
class CreateOrganizationDTO(_DTO):
    slug: str
    name: str
    timezone: str = "Europe/Moscow"
    keycloak_org_id: str | None = None


class UpdateOrganizationDTO(_DTO):
    name: str | None = None
    keycloak_org_id: str | None = None
    status: e.OrganizationStatus | None = None


class CreateOrganizationSettingsDTO(_DTO):
    organization_id: UUID


class UpdateOrganizationSettingsDTO(_DTO):
    planning_horizon_days: int | None = None
    confirmation_enabled: bool | None = None
    confirmation_lead_hours: int | None = None
    confirmation_retry_hours: int | None = None
    confirmation_max_attempts: int | None = None
    confirmation_deadline_hours: int | None = None
    unconfirmed_action: e.UnconfirmedAction | None = None
    auto_search_enabled: bool | None = None
    search_mode: e.SearchMode | None = None
    search_horizon_hours: int | None = None
    messenger_wait_minutes: int | None = None
    voice_ring_seconds: int | None = None
    voice_attempts_per_candidate: int | None = None
    voice_retry_minutes: int | None = None
    voice_parallel_calls: int | None = None
    urgent_lead_hours: int | None = None
    urgent_parallel_calls: int | None = None
    escalate_before_hours: int | None = None
    quiet_hours_start: time | None = None
    quiet_hours_end: time | None = None
    voice_daily_budget_kopecks: int | None = None
    attendance_auto_complete_hours: int | None = None
    updated_by: UUID | None = None


class CreateLaborPolicyDTO(_DTO):
    organization_id: UUID


class UpdateLaborPolicyDTO(_DTO):
    accounting_period: e.AccountingPeriod | None = None
    adjacent_mode: e.RuleMode | None = None
    adjacent_gap_minutes: int | None = None
    rest_mode: e.RuleMode | None = None
    min_rest_minutes: int | None = None
    weekly_rest_mode: e.RuleMode | None = None
    weekly_rest_minutes: int | None = None
    period_norm_mode: e.RuleMode | None = None
    overtime_cap_mode: e.RuleMode | None = None
    overtime_cap_minutes: int | None = None
    updated_by: UUID | None = None


class CreateCalendarNormDTO(_DTO):
    country: str = "RU"
    year: int
    month: int
    norm_minutes: int


class UpdateCalendarNormDTO(_DTO):
    norm_minutes: int | None = None


# сотрудники и команды
class CreateEmployeeDTO(_DTO):
    organization_id: UUID
    full_name: str
    role: e.EmployeeRole
    phone: str | None = None
    voice_enabled: bool = True
    is_schedulable: bool = True
    status: e.EmployeeStatus = e.EmployeeStatus.ACTIVE
    hired_at: date | None = None
    note: str | None = None


class UpdateEmployeeDTO(_DTO):
    full_name: str | None = None
    phone: str | None = None
    voice_enabled: bool | None = None
    role: e.EmployeeRole | None = None
    is_schedulable: bool | None = None
    status: e.EmployeeStatus | None = None
    login: str | None = None
    idp_subject: str | None = None
    hired_at: date | None = None
    dismissed_at: date | None = None
    note: str | None = None


class CreateEmployeeChannelDTO(_DTO):
    organization_id: UUID
    employee_id: UUID
    kind: e.ChannelKind
    address: str
    priority: int = 100
    is_active: bool = True
    verified_at: datetime | None = None


class UpdateEmployeeChannelDTO(_DTO):
    address: str | None = None
    is_active: bool | None = None
    priority: int | None = None
    verified_at: datetime | None = None


class CreateChannelLinkCodeDTO(_DTO):
    organization_id: UUID
    employee_id: UUID
    kind: e.ChannelKind
    code: str
    expires_at: datetime


class UpdateChannelLinkCodeDTO(_DTO):
    used_at: datetime | None = None


class CreateTeamDTO(_DTO):
    organization_id: UUID
    name: str
    commander_id: UUID
    created_by: UUID


class UpdateTeamDTO(_DTO):
    name: str | None = None
    commander_id: UUID | None = None
    is_active: bool | None = None


class CreateTeamMemberDTO(_DTO):
    organization_id: UUID
    team_id: UUID
    employee_id: UUID


class UpdateTeamMemberDTO(_DTO):
    left_at: datetime | None = None


# объекты, ресурсы, допуски
class CreateSiteDTO(_DTO):
    organization_id: UUID
    name: str
    timezone: str
    address: str | None = None


class UpdateSiteDTO(_DTO):
    name: str | None = None
    address: str | None = None
    timezone: str | None = None
    is_active: bool | None = None


class CreateResourceDTO(_DTO):
    organization_id: UUID
    site_id: UUID
    kind: e.ResourceKind
    name: str
    headcount: int = 1
    team_id: UUID | None = None


class UpdateResourceDTO(_DTO):
    name: str | None = None
    headcount: int | None = None
    team_id: UUID | None = None
    is_active: bool | None = None


class CreateShiftWindowDTO(_DTO):
    organization_id: UUID
    resource_id: UUID
    code: str
    starts_local: time
    duration_minutes: int = 720
    paid_minutes: int


class UpdateShiftWindowDTO(_DTO):
    starts_local: time | None = None
    duration_minutes: int | None = None
    paid_minutes: int | None = None
    is_active: bool | None = None


class CreateClearanceDTO(_DTO):
    organization_id: UUID
    employee_id: UUID
    site_id: UUID
    granted_at: date
    created_by: UUID
    expires_at: date | None = None


class UpdateClearanceDTO(_DTO):
    expires_at: date | None = None
    revoked_at: datetime | None = None


# график
class CreateScheduleTemplateDTO(_DTO):
    organization_id: UUID
    name: str
    cycle: list[str]


class UpdateScheduleTemplateDTO(_DTO):
    name: str | None = None
    cycle: list[str] | None = None
    is_active: bool | None = None


class CreateScheduleAssignmentDTO(_DTO):
    organization_id: UUID
    employee_id: UUID
    template_id: UUID
    resource_id: UUID
    anchor_date: date
    valid_from: date
    created_by: UUID
    valid_to: date | None = None


class UpdateScheduleAssignmentDTO(_DTO):
    valid_to: date | None = None


class CreateScheduleExceptionDTO(_DTO):
    organization_id: UUID
    assignment_id: UUID
    day: date
    created_by: UUID
    window_code: str | None = None
    comment: str | None = None


class UpdateScheduleExceptionDTO(_DTO):
    window_code: str | None = None
    comment: str | None = None


# наряды и места
class CreateDutyDTO(_DTO):
    organization_id: UUID
    resource_id: UUID
    window_code: str
    duty_date: date
    starts_at: datetime
    ends_at: datetime
    paid_minutes: int
    required_headcount: int


class UpdateDutyDTO(_DTO):
    status: e.DutyStatus | None = None
    cancelled_at: datetime | None = None
    cancelled_by: UUID | None = None


class CreateSeatDTO(_DTO):
    id: UUID
    organization_id: UUID
    duty_id: UUID
    position: int
    current_version_id: UUID
    current_status: e.SeatStatus
    current_employee_id: UUID | None = None


class UpdateSeatDTO(_DTO):
    current_version_id: UUID | None = None
    current_status: e.SeatStatus | None = None
    current_employee_id: UUID | None = None


class CreateSeatVersionDTO(_DTO):
    id: UUID
    organization_id: UUID
    seat_id: UUID
    version_no: int
    status: e.SeatStatus
    source: e.VersionSource
    employee_id: UUID | None = None
    actor_employee_id: UUID | None = None
    reason_code: e.ReasonCode | None = None
    comment: str | None = None
    rule_warnings: list[str] = []
    search_id: UUID | None = None
    offer_id: UUID | None = None
    effective_from: datetime | None = None


class NoUpdateDTO(_DTO):
    """Неизменяемые таблицы: update не поддерживается."""


class CreateAbsenceDTO(_DTO):
    organization_id: UUID
    seat_id: UUID
    seat_version_id: UUID
    employee_id: UUID
    reported_via: e.ReportedVia
    reason_code: e.ReasonCode
    reported_at: datetime
    lead_minutes: int
    comment: str | None = None


# поиск
class CreateSearchDTO(_DTO):
    organization_id: UUID
    seat_id: UUID
    stage: e.SearchStage
    urgent: bool
    opened_at: datetime
    cutoff_at: datetime
    policy_snapshot: dict[str, Any]


class UpdateSearchDTO(_DTO):
    state: e.SearchState | None = None
    stage: e.SearchStage | None = None
    messenger_started_at: datetime | None = None
    voice_started_at: datetime | None = None
    closed_at: datetime | None = None
    close_reason: e.CloseReason | None = None
    filled_version_id: UUID | None = None


class CreateSearchCandidateDTO(_DTO):
    organization_id: UUID
    search_id: UUID
    employee_id: UUID
    in_team: bool
    extra_shifts_in_period: int
    has_messenger: bool
    has_voice: bool
    rank: int | None = None
    excluded_by: list[str] = []
    warnings: list[str] = []
    last_offer_at: datetime | None = None
    rest_before_minutes: int | None = None
    rest_after_minutes: int | None = None


class CreateOfferDTO(_DTO):
    organization_id: UUID
    search_id: UUID
    employee_id: UUID
    channel: e.DeliveryChannel
    attempt_no: int = 1
    notification_id: UUID | None = None


class UpdateOfferDTO(_DTO):
    notification_id: UUID | None = None
    sent_at: datetime | None = None
    delivered_at: datetime | None = None
    answered_at: datetime | None = None
    answer: e.OfferAnswer | None = None


class CreateConfirmationDTO(_DTO):
    organization_id: UUID
    seat_id: UUID
    seat_version_id: UUID
    employee_id: UUID
    channel: e.DeliveryChannel
    attempt_no: int = 1
    notification_id: UUID | None = None
    sent_at: datetime | None = None


class UpdateConfirmationDTO(_DTO):
    notification_id: UUID | None = None
    sent_at: datetime | None = None
    answered_at: datetime | None = None
    answer: e.ConfirmationAnswer | None = None


# доставка
class CreateNotificationDTO(_DTO):
    organization_id: UUID
    employee_id: UUID
    kind: e.NotificationKind
    channel: e.DeliveryChannel
    template_params: dict[str, Any]
    scheduled_at: datetime
    status: e.NotificationStatus = e.NotificationStatus.QUEUED
    sent_at: datetime | None = None


class UpdateNotificationDTO(_DTO):
    status: e.NotificationStatus | None = None
    attempts: int | None = None
    last_error: str | None = None
    provider_ref: str | None = None
    sent_at: datetime | None = None
    delivered_at: datetime | None = None
    read_at: datetime | None = None


class CreateCallDTO(_DTO):
    organization_id: UUID
    notification_id: UUID
    employee_id: UUID
    provider: e.VoiceProvider
    provider_call_id: str
    script: e.IvrScript
    started_at: datetime


class UpdateCallDTO(_DTO):
    answered_at: datetime | None = None
    ended_at: datetime | None = None
    end_reason: e.CallEndReason | None = None
    dtmf: str | None = None
    duration_seconds: int | None = None
    cost_kopecks: int | None = None


# инфраструктурные
class CreateOutboxEventDTO(_DTO):
    event_type: str
    aggregate_type: str
    aggregate_id: UUID
    payload: dict[str, Any]
    organization_id: UUID | None = None
    available_at: datetime | None = None


class UpdateOutboxEventDTO(_DTO):
    attempts: int | None = None
    available_at: datetime | None = None
    locked_until: datetime | None = None
    processed_at: datetime | None = None
    last_error: str | None = None


class CreateWebhookEventDTO(_DTO):
    provider: str
    provider_event_id: str


class UpdateWebhookEventDTO(_DTO):
    processed_at: datetime | None = None


class CreateAuditRecordDTO(_DTO):
    organization_id: UUID
    entity: e.AuditEntity
    entity_id: UUID
    action: str
    diff: dict[str, Any]
    actor_employee_id: UUID | None = None


class CreateEmployeeWorkloadDTO(_DTO):
    employee_id: UUID
    organization_id: UUID
    period_start: date
    last_shift_end_at: datetime | None = None
    next_shift_start_at: datetime | None = None
    period_paid_minutes: int = 0
    period_norm_minutes: int = 0
    year_paid_minutes: int = 0
    year_norm_minutes: int = 0
    extra_shifts_in_period: int = 0
    last_offer_at: datetime | None = None


class UpdateEmployeeWorkloadDTO(_DTO):
    period_start: date | None = None
    last_shift_end_at: datetime | None = None
    next_shift_start_at: datetime | None = None
    period_paid_minutes: int | None = None
    period_norm_minutes: int | None = None
    year_paid_minutes: int | None = None
    year_norm_minutes: int | None = None
    extra_shifts_in_period: int | None = None
    last_offer_at: datetime | None = None
