"""Схемы мест, нарядов, поисков."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from src.constants import COMMENT_MAX_LENGTH
from src.db import enums as e
from src.schemas.common import ApiModel

ABSENCE_REASON = frozenset({e.ReasonCode.SICK, e.ReasonCode.FAMILY, e.ReasonCode.TRANSPORT, e.ReasonCode.OTHER})


class DutyOut(ApiModel):
    duty_id: UUID
    site_id: UUID
    site_name: str
    timezone: str
    resource_id: UUID
    resource_name: str
    resource_kind: e.ResourceKind
    window_code: str
    starts_at: datetime
    ends_at: datetime
    paid_minutes: int
    status: e.DutyStatus
    required_headcount: int


class VersionOut(ApiModel):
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
    employee_name: str | None = None  # ADR 0016: имя рядом с идентификатором; null — скрыт или отсутствует
    actor_name: str | None = None


class AbsenceOut(ApiModel):
    reason_code: e.ReasonCode
    comment: str | None
    reported_at: datetime


class SeatOut(ApiModel):
    seat_id: UUID
    duty: DutyOut
    position: int
    version: VersionOut
    warnings: list[str] = Field(default_factory=list)
    replacement: bool = False
    absence: AbsenceOut | None = None  # ADR 0015: только в GET /seats/mine — свой отказ, пока место свободно
    replaced_employee_name: str | None = None  # кого заменяют: последний сотрудник места, отличный от текущего


class SeatDetailOut(SeatOut):
    history: list[VersionOut] = Field(default_factory=list)


class SearchOut(ApiModel):
    search_id: UUID = Field(validation_alias=AliasChoices("search_id", "id"))
    seat_id: UUID
    state: e.SearchState
    stage: e.SearchStage
    urgent: bool
    opened_at: datetime
    cutoff_at: datetime
    closed_at: datetime | None
    close_reason: e.CloseReason | None
    # ADR 0017: сводка места; None в ответе stop_search, где отдаётся сама запись поиска
    site_name: str | None = None
    resource_name: str | None = None
    window_code: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    timezone: str | None = None
    replaced_employee_name: str | None = None
    candidates_total: int = 0
    assigned_employee_id: UUID | None = None  # ADR 0018: кто взял смену у закрытого поиска
    assigned_employee_name: str | None = None
    candidates_eligible: int = 0  # ADR 0020: подходят / с предупреждениями / исключены
    candidates_warned: int = 0
    candidates_excluded: int = 0
    iteration: int = 1
    seat_status: e.SeatStatus | None = None
    current_search_id: UUID | None = None


class CandidateOut(ApiModel):
    employee_id: UUID
    rank: int | None
    in_team: bool
    excluded_by: list[str]
    warnings: list[str]
    extra_shifts_in_period: int
    last_offer_at: datetime | None
    rest_before_minutes: int | None
    rest_after_minutes: int | None
    has_messenger: bool
    has_voice: bool
    employee_name: str | None = None  # ADR 0016


class OfferOut(ApiModel):
    offer_id: UUID = Field(validation_alias="id")
    employee_id: UUID
    channel: e.DeliveryChannel
    attempt_no: int
    sent_at: datetime | None
    answered_at: datetime | None
    answer: e.OfferAnswer | None
    employee_name: str | None = None  # ADR 0016


class AssignableOut(ApiModel):
    """ADR 0022: кандидат на ручное назначение с результатом правил для этого места."""

    employee_id: UUID
    full_name: str
    eligible: bool
    excluded_by: list[str]
    warnings: list[str]
    rest_before_minutes: int | None


class SearchDetailOut(BaseModel):
    search: SearchOut
    candidates: list[CandidateOut]
    offers: list[OfferOut]


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version_no: int = Field(ge=1)


class BookRequest(_Base):
    pass


class ConfirmRequest(_Base):
    pass


class AbsenceRequest(_Base):
    reason_code: e.ReasonCode
    comment: str | None = Field(default=None, max_length=COMMENT_MAX_LENGTH)


class AssignRequest(_Base):
    employee_id: UUID
    comment: str | None = Field(default=None, max_length=COMMENT_MAX_LENGTH)


class AttendanceRequest(_Base):
    result: e.AttendanceResult
    search_replacement: bool = False
    comment: str | None = Field(default=None, max_length=COMMENT_MAX_LENGTH)


class AbsenceResponse(BaseModel):
    seat: SeatOut
    search: SearchOut | None


class AttendanceResponse(BaseModel):
    seat: SeatOut
    replacement: SeatOut | None


class DutyCancelOut(ApiModel):
    duty_id: UUID = Field(validation_alias="id")
    status: e.DutyStatus
    cancelled_at: datetime | None
