"""ORM-модели сервиса shifts. Контракт — docs/shifts/data-model.md; миграция — migrations/versions."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PG_UUID, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from sched_services.database import Base, CreatedAtMixin, TimestampMixin, uuid_pk
from src.db import enums as e


def pg_enum(enum_cls: type[Any], name: str) -> Enum:
    """PostgreSQL ENUM со значениями (не именами) членов StrEnum."""
    return Enum(enum_cls, name=name, values_callable=lambda cls: [member.value for member in cls])


def org_fk() -> Mapped[UUID]:
    return mapped_column(PG_UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False, index=True)


def fk(target: str, *, nullable: bool = False) -> Mapped[UUID]:
    return mapped_column(PG_UUID(as_uuid=True), ForeignKey(target), nullable=nullable)


# ---------------------------------------------------------------- организации


class Organization(TimestampMixin, Base):
    __tablename__ = "organizations"

    id: Mapped[UUID] = uuid_pk()
    slug: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default="Europe/Moscow")
    keycloak_org_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    status: Mapped[e.OrganizationStatus] = mapped_column(
        pg_enum(e.OrganizationStatus, "organization_status"), nullable=False, server_default="active"
    )


class OrganizationSettings(Base):
    __tablename__ = "organization_settings"

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id"), primary_key=True
    )
    planning_horizon_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default="28")
    confirmation_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    confirmation_lead_hours: Mapped[int] = mapped_column(Integer, nullable=False, server_default="18")
    confirmation_retry_hours: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    confirmation_max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="2")
    confirmation_deadline_hours: Mapped[int] = mapped_column(Integer, nullable=False, server_default="6")
    unconfirmed_action: Mapped[e.UnconfirmedAction] = mapped_column(
        pg_enum(e.UnconfirmedAction, "unconfirmed_action"), nullable=False, server_default="notify_commander"
    )
    auto_search_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    search_mode: Mapped[e.SearchMode] = mapped_column(
        pg_enum(e.SearchMode, "search_mode"), nullable=False, server_default="board_only"
    )
    search_horizon_hours: Mapped[int] = mapped_column(Integer, nullable=False, server_default="72")
    messenger_wait_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="15")
    voice_ring_seconds: Mapped[int] = mapped_column(Integer, nullable=False, server_default="30")
    voice_attempts_per_candidate: Mapped[int] = mapped_column(Integer, nullable=False, server_default="2")
    voice_retry_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="20")
    voice_parallel_calls: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    urgent_lead_hours: Mapped[int] = mapped_column(Integer, nullable=False, server_default="6")
    urgent_parallel_calls: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    escalate_before_hours: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    quiet_hours_start: Mapped[time] = mapped_column(Time, nullable=False, server_default="22:00")
    quiet_hours_end: Mapped[time] = mapped_column(Time, nullable=False, server_default="07:00")
    voice_daily_budget_kopecks: Mapped[int | None] = mapped_column(Integer)
    attendance_auto_complete_hours: Mapped[int | None] = mapped_column(Integer)
    updated_by: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("employees.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()"), onupdate=text("now()")
    )


class LaborPolicy(Base):
    __tablename__ = "labor_policies"

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id"), primary_key=True
    )
    accounting_period: Mapped[e.AccountingPeriod] = mapped_column(
        pg_enum(e.AccountingPeriod, "accounting_period"), nullable=False, server_default="month"
    )
    adjacent_mode: Mapped[e.RuleMode] = mapped_column(
        pg_enum(e.RuleMode, "rule_mode"), nullable=False, server_default="block"
    )
    adjacent_gap_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    rest_mode: Mapped[e.RuleMode] = mapped_column(
        pg_enum(e.RuleMode, "rule_mode"), nullable=False, server_default="warn"
    )
    min_rest_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="720")
    weekly_rest_mode: Mapped[e.RuleMode] = mapped_column(
        pg_enum(e.RuleMode, "rule_mode"), nullable=False, server_default="warn"
    )
    weekly_rest_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="2520")
    period_norm_mode: Mapped[e.RuleMode] = mapped_column(
        pg_enum(e.RuleMode, "rule_mode"), nullable=False, server_default="warn"
    )
    overtime_cap_mode: Mapped[e.RuleMode] = mapped_column(
        pg_enum(e.RuleMode, "rule_mode"), nullable=False, server_default="warn"
    )
    overtime_cap_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="7200")
    updated_by: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("employees.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()"), onupdate=text("now()")
    )


class CalendarNorm(Base):
    __tablename__ = "calendar_norms"
    __table_args__ = (UniqueConstraint("country", "year", "month"),)

    id: Mapped[UUID] = uuid_pk()
    country: Mapped[str] = mapped_column(String(2), nullable=False, server_default="RU")
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    norm_minutes: Mapped[int] = mapped_column(Integer, nullable=False)


# ---------------------------------------------------------------- сотрудники и команды


class Employee(TimestampMixin, Base):
    __tablename__ = "employees"
    __table_args__ = (
        UniqueConstraint("organization_id", "login"),
        Index("ix_employees_org_status", "organization_id", "status"),
        Index("ix_employees_org_role", "organization_id", "role"),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(16))
    voice_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    role: Mapped[e.EmployeeRole] = mapped_column(pg_enum(e.EmployeeRole, "employee_role"), nullable=False)
    is_schedulable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    status: Mapped[e.EmployeeStatus] = mapped_column(
        pg_enum(e.EmployeeStatus, "employee_status"), nullable=False, server_default="active"
    )
    login: Mapped[str | None] = mapped_column(String(32))
    idp_subject: Mapped[str | None] = mapped_column(String(64), unique=True)
    hired_at: Mapped[date | None] = mapped_column(Date)
    dismissed_at: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(1000))


class EmployeeChannel(CreatedAtMixin, Base):
    __tablename__ = "employee_channels"
    __table_args__ = (
        UniqueConstraint("employee_id", "kind"),
        UniqueConstraint("organization_id", "kind", "address"),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    employee_id: Mapped[UUID] = fk("employees.id")
    kind: Mapped[e.ChannelKind] = mapped_column(pg_enum(e.ChannelKind, "channel_kind"), nullable=False)
    address: Mapped[str] = mapped_column(String(200), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    priority: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="100")
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChannelLinkCode(CreatedAtMixin, Base):
    __tablename__ = "channel_link_codes"
    __table_args__ = (
        Index("uq_channel_link_codes_active", "code", unique=True, postgresql_where=text("used_at IS NULL")),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    employee_id: Mapped[UUID] = fk("employees.id")
    kind: Mapped[e.ChannelKind] = mapped_column(pg_enum(e.ChannelKind, "channel_kind"), nullable=False)
    code: Mapped[str] = mapped_column(String(6), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Team(TimestampMixin, Base):
    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    commander_id: Mapped[UUID] = fk("employees.id")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_by: Mapped[UUID] = fk("employees.id")


class TeamMember(Base):
    __tablename__ = "team_members"
    __table_args__ = (
        Index("uq_team_members_active", "employee_id", unique=True, postgresql_where=text("left_at IS NULL")),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    team_id: Mapped[UUID] = fk("teams.id")
    employee_id: Mapped[UUID] = fk("employees.id")
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- объекты, ресурсы, допуски


class Site(TimestampMixin, Base):
    __tablename__ = "sites"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    address: Mapped[str | None] = mapped_column(String(500))
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class Resource(TimestampMixin, Base):
    __tablename__ = "resources"
    __table_args__ = (
        UniqueConstraint("site_id", "name"),
        CheckConstraint("headcount BETWEEN 1 AND 2", name="headcount_range"),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    site_id: Mapped[UUID] = fk("sites.id")
    kind: Mapped[e.ResourceKind] = mapped_column(pg_enum(e.ResourceKind, "resource_kind"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    headcount: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="1")
    team_id: Mapped[UUID | None] = fk("teams.id", nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class ShiftWindow(CreatedAtMixin, Base):
    __tablename__ = "shift_windows"
    __table_args__ = (
        UniqueConstraint("resource_id", "code"),
        CheckConstraint("duration_minutes BETWEEN 60 AND 1440", name="duration_range"),
        CheckConstraint("paid_minutes BETWEEN 1 AND duration_minutes", name="paid_range"),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    resource_id: Mapped[UUID] = fk("resources.id")
    code: Mapped[str] = mapped_column(String(8), nullable=False)
    starts_local: Mapped[time] = mapped_column(Time, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="720")
    paid_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class Clearance(CreatedAtMixin, Base):
    __tablename__ = "clearances"
    __table_args__ = (
        Index(
            "uq_clearances_active", "employee_id", "site_id", unique=True, postgresql_where=text("revoked_at IS NULL")
        ),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    employee_id: Mapped[UUID] = fk("employees.id")
    site_id: Mapped[UUID] = fk("sites.id")
    granted_at: Mapped[date] = mapped_column(Date, nullable=False)
    expires_at: Mapped[date | None] = mapped_column(Date)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[UUID] = fk("employees.id")


# ---------------------------------------------------------------- график


class ScheduleTemplate(TimestampMixin, Base):
    __tablename__ = "schedule_templates"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    cycle: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class ScheduleAssignment(CreatedAtMixin, Base):
    __tablename__ = "schedule_assignments"
    __table_args__ = (
        ExcludeConstraint(
            (text("employee_id"), "="),
            (text("daterange(valid_from, valid_to, '[]')"), "&&"),
            using="gist",
            name="ex_schedule_assignments_employee_period",
        ),
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="valid_range"),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    employee_id: Mapped[UUID] = fk("employees.id")
    template_id: Mapped[UUID] = fk("schedule_templates.id")
    resource_id: Mapped[UUID] = fk("resources.id")
    anchor_date: Mapped[date] = mapped_column(Date, nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[UUID] = fk("employees.id")


# ---------------------------------------------------------------- наряды и места


class ScheduleException(CreatedAtMixin, Base):
    """Точечная правка одного дня назначения (ADR 0024): окно вместо цикла или выходной."""

    __tablename__ = "schedule_exceptions"
    __table_args__ = (UniqueConstraint("assignment_id", "day"),)

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    assignment_id: Mapped[UUID] = fk("schedule_assignments.id")
    day: Mapped[date] = mapped_column(Date, nullable=False)
    window_code: Mapped[str | None] = mapped_column(String(8))  # NULL — выходной
    comment: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[UUID] = fk("employees.id")


class Duty(CreatedAtMixin, Base):
    __tablename__ = "duties"
    __table_args__ = (
        UniqueConstraint("resource_id", "duty_date", "window_code"),
        Index("ix_duties_org_starts", "organization_id", "starts_at"),
        CheckConstraint("ends_at > starts_at", name="window_positive"),
        CheckConstraint("required_headcount BETWEEN 1 AND 2", name="headcount_range"),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    resource_id: Mapped[UUID] = fk("resources.id")
    window_code: Mapped[str] = mapped_column(String(8), nullable=False)
    duty_date: Mapped[date] = mapped_column(Date, nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    paid_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    required_headcount: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[e.DutyStatus] = mapped_column(
        pg_enum(e.DutyStatus, "duty_status"), nullable=False, server_default="planned"
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[UUID | None] = fk("employees.id", nullable=True)


class Seat(CreatedAtMixin, Base):
    __tablename__ = "seats"
    __table_args__ = (
        UniqueConstraint("duty_id", "position"),
        Index("ix_seats_org_status", "organization_id", "current_status"),
        Index(
            "ix_seats_current_employee",
            "current_employee_id",
            postgresql_where=text("current_employee_id IS NOT NULL"),
        ),
        CheckConstraint("position BETWEEN 1 AND 2", name="position_range"),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    duty_id: Mapped[UUID] = fk("duties.id")
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    current_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("seat_versions.id", use_alter=True, deferrable=True, initially="DEFERRED"),
        nullable=False,
    )
    current_status: Mapped[e.SeatStatus] = mapped_column(pg_enum(e.SeatStatus, "seat_status"), nullable=False)
    current_employee_id: Mapped[UUID | None] = fk("employees.id", nullable=True)


class SeatVersion(CreatedAtMixin, Base):
    __tablename__ = "seat_versions"
    __table_args__ = (
        UniqueConstraint("seat_id", "version_no"),
        Index("ix_seat_versions_employee_created", "employee_id", "created_at"),
        Index("ix_seat_versions_org_created", "organization_id", "created_at"),
        CheckConstraint("version_no >= 1", name="version_positive"),
        CheckConstraint(
            "(status IN ('planned','confirmed','completed','no_show') AND employee_id IS NOT NULL) OR "
            "(status IN ('open','searching','escalated') AND employee_id IS NULL) OR status = 'cancelled'",
            name="employee_by_status",
        ),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    seat_id: Mapped[UUID] = fk("seats.id")
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[e.SeatStatus] = mapped_column(pg_enum(e.SeatStatus, "seat_status"), nullable=False)
    employee_id: Mapped[UUID | None] = fk("employees.id", nullable=True)
    source: Mapped[e.VersionSource] = mapped_column(pg_enum(e.VersionSource, "version_source"), nullable=False)
    actor_employee_id: Mapped[UUID | None] = fk("employees.id", nullable=True)
    reason_code: Mapped[e.ReasonCode | None] = mapped_column(pg_enum(e.ReasonCode, "reason_code"))
    comment: Mapped[str | None] = mapped_column(String(500))
    rule_warnings: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    search_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("searches.id", use_alter=True), nullable=True
    )
    offer_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("offers.id", use_alter=True), nullable=True
    )
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Absence(CreatedAtMixin, Base):
    __tablename__ = "absences"
    __table_args__ = (
        Index("ix_absences_org_employee_reported", "organization_id", "employee_id", "reported_at"),
        CheckConstraint("lead_minutes >= 0", name="lead_non_negative"),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    seat_id: Mapped[UUID] = fk("seats.id")
    seat_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("seat_versions.id"), nullable=False, unique=True
    )
    employee_id: Mapped[UUID] = fk("employees.id")
    reported_via: Mapped[e.ReportedVia] = mapped_column(pg_enum(e.ReportedVia, "reported_via"), nullable=False)
    reason_code: Mapped[e.ReasonCode] = mapped_column(pg_enum(e.ReasonCode, "reason_code"), nullable=False)
    comment: Mapped[str | None] = mapped_column(String(500))
    reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lead_minutes: Mapped[int] = mapped_column(Integer, nullable=False)


# ---------------------------------------------------------------- поиск


class Search(CreatedAtMixin, Base):
    __tablename__ = "searches"
    __table_args__ = (
        Index("uq_searches_active", "seat_id", unique=True, postgresql_where=text("state = 'active'")),
        Index("ix_searches_org_state", "organization_id", "state"),
    )

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    seat_id: Mapped[UUID] = fk("seats.id")
    state: Mapped[e.SearchState] = mapped_column(
        pg_enum(e.SearchState, "search_state"), nullable=False, server_default="active"
    )
    stage: Mapped[e.SearchStage] = mapped_column(pg_enum(e.SearchStage, "search_stage"), nullable=False)
    urgent: Mapped[bool] = mapped_column(Boolean, nullable=False)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    messenger_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voice_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cutoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    close_reason: Mapped[e.CloseReason | None] = mapped_column(pg_enum(e.CloseReason, "close_reason"))
    filled_version_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("seat_versions.id", use_alter=True), nullable=True
    )
    policy_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class SearchCandidate(CreatedAtMixin, Base):
    __tablename__ = "search_candidates"
    __table_args__ = (UniqueConstraint("search_id", "employee_id"),)

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    search_id: Mapped[UUID] = fk("searches.id")
    employee_id: Mapped[UUID] = fk("employees.id")
    rank: Mapped[int | None] = mapped_column(Integer)
    excluded_by: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    warnings: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    in_team: Mapped[bool] = mapped_column(Boolean, nullable=False)
    extra_shifts_in_period: Mapped[int] = mapped_column(Integer, nullable=False)
    last_offer_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rest_before_minutes: Mapped[int | None] = mapped_column(Integer)
    rest_after_minutes: Mapped[int | None] = mapped_column(Integer)
    has_messenger: Mapped[bool] = mapped_column(Boolean, nullable=False)
    has_voice: Mapped[bool] = mapped_column(Boolean, nullable=False)


class Offer(CreatedAtMixin, Base):
    __tablename__ = "offers"
    __table_args__ = (UniqueConstraint("search_id", "employee_id", "channel", "attempt_no"),)

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    search_id: Mapped[UUID] = fk("searches.id")
    employee_id: Mapped[UUID] = fk("employees.id")
    channel: Mapped[e.DeliveryChannel] = mapped_column(pg_enum(e.DeliveryChannel, "delivery_channel"), nullable=False)
    attempt_no: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="1")
    notification_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("notifications.id", use_alter=True), nullable=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answer: Mapped[e.OfferAnswer | None] = mapped_column(pg_enum(e.OfferAnswer, "offer_answer"))


class Confirmation(CreatedAtMixin, Base):
    __tablename__ = "confirmations"
    __table_args__ = (UniqueConstraint("seat_version_id", "attempt_no"),)

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    seat_id: Mapped[UUID] = fk("seats.id")
    seat_version_id: Mapped[UUID] = fk("seat_versions.id")
    employee_id: Mapped[UUID] = fk("employees.id")
    channel: Mapped[e.DeliveryChannel] = mapped_column(pg_enum(e.DeliveryChannel, "delivery_channel"), nullable=False)
    attempt_no: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="1")
    notification_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("notifications.id", use_alter=True), nullable=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answer: Mapped[e.ConfirmationAnswer | None] = mapped_column(pg_enum(e.ConfirmationAnswer, "confirmation_answer"))


# ---------------------------------------------------------------- доставка


class Notification(CreatedAtMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_status_scheduled", "status", "scheduled_at"),)

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    employee_id: Mapped[UUID] = fk("employees.id")
    kind: Mapped[e.NotificationKind] = mapped_column(pg_enum(e.NotificationKind, "notification_kind"), nullable=False)
    channel: Mapped[e.DeliveryChannel] = mapped_column(pg_enum(e.DeliveryChannel, "delivery_channel"), nullable=False)
    template_params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[e.NotificationStatus] = mapped_column(
        pg_enum(e.NotificationStatus, "notification_status"), nullable=False, server_default="queued"
    )
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    last_error: Mapped[str | None] = mapped_column(String(500))
    provider_ref: Mapped[str | None] = mapped_column(String(200))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Call(CreatedAtMixin, Base):
    __tablename__ = "calls"

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    notification_id: Mapped[UUID] = fk("notifications.id")
    employee_id: Mapped[UUID] = fk("employees.id")
    provider: Mapped[e.VoiceProvider] = mapped_column(pg_enum(e.VoiceProvider, "voice_provider"), nullable=False)
    provider_call_id: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    script: Mapped[e.IvrScript] = mapped_column(pg_enum(e.IvrScript, "ivr_script"), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_reason: Mapped[e.CallEndReason | None] = mapped_column(pg_enum(e.CallEndReason, "call_end_reason"))
    dtmf: Mapped[str | None] = mapped_column(String(8))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    cost_kopecks: Mapped[int | None] = mapped_column(Integer)


# ---------------------------------------------------------------- инфраструктурные


class OutboxEvent(Base):
    __tablename__ = "outbox"
    __table_args__ = (Index("ix_outbox_pending", "available_at", postgresql_where=text("processed_at IS NULL")),)

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("organizations.id"))
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_type: Mapped[str] = mapped_column(String(32), nullable=False)
    aggregate_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(500))


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    __table_args__ = (UniqueConstraint("provider", "provider_event_id"),)

    id: Mapped[UUID] = uuid_pk()
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_event_id: Mapped[str] = mapped_column(String(200), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditRecord(CreatedAtMixin, Base):
    __tablename__ = "audit_records"
    __table_args__ = (Index("ix_audit_records_org_created", "organization_id", "created_at"),)

    id: Mapped[UUID] = uuid_pk()
    organization_id: Mapped[UUID] = org_fk()
    entity: Mapped[e.AuditEntity] = mapped_column(pg_enum(e.AuditEntity, "audit_entity"), nullable=False)
    entity_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    actor_employee_id: Mapped[UUID | None] = fk("employees.id", nullable=True)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    diff: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class EmployeeWorkload(Base):
    __tablename__ = "employee_workloads"

    employee_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("employees.id"), primary_key=True)
    organization_id: Mapped[UUID] = org_fk()
    last_shift_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_shift_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_paid_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    period_norm_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    year_paid_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    year_norm_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    extra_shifts_in_period: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_offer_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()"), onupdate=text("now()")
    )


TENANT_TABLES: tuple[str, ...] = tuple(
    table.name for table in Base.metadata.sorted_tables if "organization_id" in table.c and table.name not in {"outbox"}
)
