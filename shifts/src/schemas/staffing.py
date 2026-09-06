"""Схемы объектов, ресурсов, окон, допусков, шаблонов, назначений графика."""

from __future__ import annotations

from datetime import date, datetime, time
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.db import enums as e
from src.schemas.common import ApiModel

WINDOW_CODE = r"^[A-Z][A-Z0-9]{0,7}$"
CYCLE_ITEM_RE = r"^(-|[A-Z][A-Z0-9]{0,7})$"


class SiteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    timezone: str | None = Field(default=None, max_length=64)


class SitePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    timezone: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None


class SiteOut(ApiModel):
    site_id: UUID = Field(validation_alias="id")
    name: str
    address: str | None
    timezone: str
    is_active: bool


class ResourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site_id: UUID
    kind: e.ResourceKind
    name: str = Field(min_length=1, max_length=100)
    headcount: int = Field(default=1, ge=1, le=2)
    team_id: UUID | None = None


class ResourcePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=100)
    headcount: int | None = Field(default=None, ge=1, le=2)
    team_id: UUID | None = None
    is_active: bool | None = None


class ResourceOut(ApiModel):
    resource_id: UUID = Field(validation_alias="id")
    site_id: UUID
    kind: e.ResourceKind
    name: str
    headcount: int
    team_id: UUID | None
    is_active: bool


class WindowIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=WINDOW_CODE)
    starts_local: time
    duration_minutes: int = Field(default=720, ge=60, le=1440)
    paid_minutes: int = Field(ge=1, le=1440)


class WindowsPut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    windows: list[WindowIn] = Field(min_length=1, max_length=10)


class WindowOut(ApiModel):
    window_id: UUID = Field(validation_alias="id")
    code: str
    starts_local: time
    duration_minutes: int
    paid_minutes: int
    is_active: bool


class ClearanceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    granted_at: date
    expires_at: date | None = None


class ClearanceOut(ApiModel):
    clearance_id: UUID = Field(validation_alias="id")
    employee_id: UUID
    site_id: UUID
    granted_at: date
    expires_at: date | None
    revoked_at: datetime | None
    restored_seats: int = 0  # ADR 0019: сколько мест, открытых отзывом, вернулись сотруднику при выдаче


class TemplateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    cycle: list[str] = Field(min_length=2, max_length=31)


class TemplatePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=100)
    cycle: list[str] | None = Field(default=None, min_length=2, max_length=31)
    is_active: bool | None = None


class TemplateOut(ApiModel):
    template_id: UUID = Field(validation_alias="id")
    name: str
    cycle: list[str]
    is_active: bool


class WindowCatalogOut(ApiModel):
    """Окно в каталоге организации: конструктор графика показывает код вместе с временем (ADR 0024)."""

    window_id: UUID
    resource_id: UUID
    resource_name: str
    site_name: str
    code: str
    starts_local: time
    duration_minutes: int
    paid_minutes: int


class PlanDayOut(ApiModel):
    """День плана назначения: что стоит по циклу или правке и что из этого уже стало сменой."""

    day: date
    window_code: str | None
    source: str  # cycle | exception
    starts_at: datetime | None
    ends_at: datetime | None
    duty_id: UUID | None
    seat_id: UUID | None
    seat_status: e.SeatStatus | None
    comment: str | None


class ExceptionPut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    window_code: str | None = Field(default=None, pattern=WINDOW_CODE)  # null — выходной
    comment: str | None = Field(default=None, max_length=200)


class ExceptionAppliedOut(ApiModel):
    """Что изменила правка дня: созданные наряд и место либо освобождённое место сотрудника."""

    day: date
    window_code: str | None
    duties_created: int
    seats_created: int
    released_seats: int


class AssignmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_id: UUID
    template_id: UUID
    resource_id: UUID
    anchor_date: date
    valid_from: date
    valid_to: date | None = None


class AssignmentPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    valid_to: date


class AssignmentOut(ApiModel):
    assignment_id: UUID = Field(validation_alias="id")
    employee_id: UUID
    template_id: UUID
    resource_id: UUID
    anchor_date: date
    valid_from: date
    valid_to: date | None
