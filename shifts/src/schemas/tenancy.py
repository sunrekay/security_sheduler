"""Схемы сотрудников, логинов, каналов, команд, настроек."""

from __future__ import annotations

from datetime import date, datetime, time
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.db import enums as e
from src.schemas.common import ApiModel

PHONE = r"^\+[1-9][0-9]{7,14}$"
LOGIN = r"^[a-z][a-z0-9_]{2,31}$"


class ChannelOut(ApiModel):
    kind: e.ChannelKind
    address: str
    priority: int
    is_active: bool


class EmployeeOut(ApiModel):
    employee_id: UUID = Field(validation_alias="id")
    full_name: str
    phone: str | None
    voice_enabled: bool
    role: e.EmployeeRole
    is_schedulable: bool
    status: e.EmployeeStatus
    login: str | None
    has_login: bool = False
    hired_at: date | None
    dismissed_at: date | None
    note: str | None


class MeOut(BaseModel):
    employee_id: UUID
    organization_id: UUID
    organization_slug: str
    organization_name: str
    organization_timezone: str
    full_name: str
    role: e.EmployeeRole
    is_schedulable: bool
    status: e.EmployeeStatus
    login: str | None
    channels: list[ChannelOut]


class EmployeeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str = Field(min_length=1, max_length=200)
    role: e.EmployeeRole
    phone: str | None = Field(default=None, pattern=PHONE)
    voice_enabled: bool = True
    is_schedulable: bool = True
    hired_at: date | None = None
    note: str | None = Field(default=None, max_length=1000)


class EmployeePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    phone: str | None = Field(default=None, pattern=PHONE)
    voice_enabled: bool | None = None
    role: e.EmployeeRole | None = None
    is_schedulable: bool | None = None
    status: e.EmployeeStatus | None = None
    hired_at: date | None = None
    note: str | None = Field(default=None, max_length=1000)


class EmployeePage(BaseModel):
    items: list[EmployeeOut]
    next_cursor: UUID | None


class LoginIssueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    login: str = Field(pattern=LOGIN)
    password: str | None = Field(None, min_length=8, max_length=64)  # задаёт администратор; без него — сгенерированный


class LoginIssueResponse(BaseModel):
    employee: EmployeeOut
    username: str
    password: str  # показывается один раз, в базе не хранится


class PasswordResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str | None = Field(None, min_length=8, max_length=64)


class PasswordResetResponse(BaseModel):
    password: str  # показывается один раз, в базе не хранится


class LinkCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: e.ChannelKind


class LinkCodeOut(ApiModel):
    code: str
    kind: e.ChannelKind
    expires_at: datetime


class EmailChannelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    address: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)


class NotificationOut(ApiModel):
    notification_id: UUID = Field(validation_alias="id")
    kind: e.NotificationKind
    channel: e.DeliveryChannel
    template_params: dict[str, object]
    status: e.NotificationStatus
    created_at: datetime
    delivered_at: datetime | None
    read_at: datetime | None


class TeamCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    commander_id: UUID | None = None


class TeamPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=100)
    commander_id: UUID | None = None
    is_active: bool | None = None


class TeamOut(ApiModel):
    team_id: UUID = Field(validation_alias="id")
    name: str
    commander_id: UUID
    is_active: bool


class TeamMemberOut(ApiModel):
    employee_id: UUID
    joined_at: datetime


class SubordinateOut(BaseModel):
    employee_id: UUID
    full_name: str
    phone: str | None
    status: e.EmployeeStatus
    is_schedulable: bool
    team_id: UUID
    team_name: str
    joined_at: datetime


class NextConfirmationOut(BaseModel):
    """Ближайшая неподтверждённая смена: место, начало и срок ответа."""

    seat_id: UUID
    starts_at: datetime
    due_at: datetime


class EmployeeSummaryOut(BaseModel):
    """ADR 0022: сводка сотрудника — нагрузка периода, отказы и неявки за 90 дней, ближайшее подтверждение, проблемы."""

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
    next_confirmation: NextConfirmationOut | None
    declined_open: int
    unconfirmed_soon: int


class TeamResourcesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resource_ids: list[UUID] = Field(max_length=200)


class SettingsOut(ApiModel):
    planning_horizon_days: int
    confirmation_enabled: bool
    confirmation_lead_hours: int
    confirmation_retry_hours: int
    confirmation_max_attempts: int
    confirmation_deadline_hours: int
    unconfirmed_action: e.UnconfirmedAction
    auto_search_enabled: bool
    search_mode: e.SearchMode
    search_horizon_hours: int
    messenger_wait_minutes: int
    voice_ring_seconds: int
    voice_attempts_per_candidate: int
    voice_retry_minutes: int
    voice_parallel_calls: int
    urgent_lead_hours: int
    urgent_parallel_calls: int
    escalate_before_hours: int
    quiet_hours_start: time
    quiet_hours_end: time
    voice_daily_budget_kopecks: int | None
    attendance_auto_complete_hours: int | None


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    planning_horizon_days: int | None = Field(default=None, ge=7, le=90)
    confirmation_enabled: bool | None = None
    confirmation_lead_hours: int | None = Field(default=None, ge=2, le=72)
    confirmation_retry_hours: int | None = Field(default=None, ge=1, le=24)
    confirmation_max_attempts: int | None = Field(default=None, ge=1, le=5)
    confirmation_deadline_hours: int | None = Field(default=None, ge=1, le=48)
    unconfirmed_action: e.UnconfirmedAction | None = None
    auto_search_enabled: bool | None = None
    search_mode: e.SearchMode | None = None
    search_horizon_hours: int | None = Field(default=None, ge=6, le=336)
    messenger_wait_minutes: int | None = Field(default=None, ge=1, le=180)
    voice_ring_seconds: int | None = Field(default=None, ge=15, le=60)
    voice_attempts_per_candidate: int | None = Field(default=None, ge=1, le=3)
    voice_retry_minutes: int | None = Field(default=None, ge=1, le=120)
    voice_parallel_calls: int | None = Field(default=None, ge=1, le=5)
    urgent_lead_hours: int | None = Field(default=None, ge=1, le=24)
    urgent_parallel_calls: int | None = Field(default=None, ge=1, le=5)
    escalate_before_hours: int | None = Field(default=None, ge=1, le=24)
    quiet_hours_start: time | None = None
    quiet_hours_end: time | None = None
    voice_daily_budget_kopecks: int | None = Field(default=None, gt=0)
    attendance_auto_complete_hours: int | None = Field(default=None, ge=1, le=168)


class PolicyOut(ApiModel):
    accounting_period: e.AccountingPeriod
    adjacent_mode: e.RuleMode
    adjacent_gap_minutes: int
    rest_mode: e.RuleMode
    min_rest_minutes: int
    weekly_rest_mode: e.RuleMode
    weekly_rest_minutes: int
    period_norm_mode: e.RuleMode
    overtime_cap_mode: e.RuleMode
    overtime_cap_minutes: int


class PolicyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accounting_period: e.AccountingPeriod | None = None
    adjacent_mode: e.RuleMode | None = None
    adjacent_gap_minutes: int | None = Field(default=None, ge=0, le=180)
    rest_mode: e.RuleMode | None = None
    min_rest_minutes: int | None = Field(default=None, ge=60, le=1440)
    weekly_rest_mode: e.RuleMode | None = None
    weekly_rest_minutes: int | None = Field(default=None, ge=1440, le=4320)
    period_norm_mode: e.RuleMode | None = None
    overtime_cap_mode: e.RuleMode | None = None
    overtime_cap_minutes: int | None = Field(default=None, ge=0, le=14400)
