"""Перечисления домена. Значения — контракт docs/shifts/data-model.md."""

from __future__ import annotations

from enum import StrEnum


class OrganizationStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"


class EmployeeRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    COMMANDER = "commander"
    GUARD = "guard"


class EmployeeStatus(StrEnum):
    ACTIVE = "active"
    ON_LEAVE = "on_leave"
    SUSPENDED = "suspended"
    DISMISSED = "dismissed"


class ChannelKind(StrEnum):
    TELEGRAM = "telegram"
    MAX = "max"
    EMAIL = "email"


class DeliveryChannel(StrEnum):
    INAPP = "inapp"
    TELEGRAM = "telegram"
    MAX = "max"
    EMAIL = "email"
    VOICE = "voice"


class ResourceKind(StrEnum):
    POST = "post"
    VEHICLE = "vehicle"


class DutyStatus(StrEnum):
    PLANNED = "planned"
    CANCELLED = "cancelled"


class SeatStatus(StrEnum):
    PLANNED = "planned"
    CONFIRMED = "confirmed"
    OPEN = "open"
    SEARCHING = "searching"
    ESCALATED = "escalated"
    COMPLETED = "completed"
    NO_SHOW = "no_show"
    CANCELLED = "cancelled"


class VersionSource(StrEnum):
    TEMPLATE = "template"
    MANUAL = "manual"
    BOOKING = "booking"
    OUTREACH = "outreach"
    CONFIRMATION = "confirmation"
    ATTENDANCE = "attendance"
    SYSTEM = "system"


class ReasonCode(StrEnum):
    SICK = "sick"
    FAMILY = "family"
    TRANSPORT = "transport"
    OTHER = "other"
    NO_CONFIRMATION = "no_confirmation"
    SCHEDULE_ENDED = "schedule_ended"
    TEAM_CHANGE = "team_change"
    ON_LEAVE = "on_leave"
    SUSPENDED = "suspended"
    DISMISSED = "dismissed"
    CLEARANCE_REVOKED = "clearance_revoked"
    DUTY_CANCELLED = "duty_cancelled"
    NO_SHOW_REPLACEMENT = "no_show_replacement"
    SCHEDULE_EXCEPTION = "schedule_exception"


class ReportedVia(StrEnum):
    COMMANDER = "commander"
    ADMIN = "admin"
    CONFIRMATION_INAPP = "confirmation_inapp"
    CONFIRMATION_MESSENGER = "confirmation_messenger"
    CONFIRMATION_VOICE = "confirmation_voice"
    SYSTEM = "system"


class SearchState(StrEnum):
    ACTIVE = "active"
    FILLED = "filled"
    ESCALATED = "escalated"
    CANCELLED = "cancelled"


class SearchStage(StrEnum):
    BOARD = "board"
    MESSENGER = "messenger"
    VOICE = "voice"
    ESCALATED = "escalated"


class CloseReason(StrEnum):
    ACCEPTED = "accepted"
    BOOKED = "booked"
    MANUAL = "manual"
    EXHAUSTED = "exhausted"
    CUTOFF = "cutoff"
    STOPPED = "stopped"
    CANCELLED = "cancelled"


class OfferAnswer(StrEnum):
    ACCEPTED = "accepted"
    DECLINED = "declined"
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    FAILED = "failed"
    LOST = "lost"
    EXPIRED = "expired"


class ConfirmationAnswer(StrEnum):
    YES = "yes"
    NO = "no"
    NO_ANSWER = "no_answer"
    FAILED = "failed"


class NotificationKind(StrEnum):
    CONFIRMATION = "confirmation"
    OFFER = "offer"
    OFFER_CLOSED = "offer_closed"
    SEAT_ASSIGNED = "seat_assigned"
    ESCALATION = "escalation"
    UNCONFIRMED = "unconfirmed"
    SCHEDULE_CONFLICT = "schedule_conflict"
    DIGEST = "digest"


class NotificationStatus(StrEnum):
    QUEUED = "queued"
    SENDING = "sending"
    SENT = "sent"
    DELIVERED = "delivered"
    FAILED = "failed"
    CANCELLED = "cancelled"


class CallEndReason(StrEnum):
    COMPLETED = "completed"
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    FAILED = "failed"
    CANCELLED = "cancelled"


class IvrScript(StrEnum):
    CONFIRMATION = "confirmation"
    OFFER = "offer"


class VoiceProvider(StrEnum):
    FAKE = "fake"


class RuleMode(StrEnum):
    BLOCK = "block"
    WARN = "warn"
    OFF = "off"


class RuleCode(StrEnum):
    R_ADJACENT = "R_ADJACENT"
    R_REST = "R_REST"
    R_WEEKLY_REST = "R_WEEKLY_REST"
    R_PERIOD_NORM = "R_PERIOD_NORM"
    R_OVERTIME_CAP = "R_OVERTIME_CAP"


class FilterCode(StrEnum):
    F_STATUS = "F_STATUS"
    F_CLEARANCE = "F_CLEARANCE"
    F_OVERLAP = "F_OVERLAP"
    F_REPLACED = "F_REPLACED"  # ADR 0018: бывший сотрудник места — отказ, невыход, неявка
    F_UNREACHABLE = "F_UNREACHABLE"


class AccountingPeriod(StrEnum):
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"


class UnconfirmedAction(StrEnum):
    NOTIFY_COMMANDER = "notify_commander"
    OPEN_SEAT = "open_seat"


class SearchMode(StrEnum):
    BOARD_ONLY = "board_only"
    MESSENGER = "messenger"
    FULL = "full"


class AttendanceResult(StrEnum):
    COMPLETED = "completed"
    NO_SHOW = "no_show"


class AuditEntity(StrEnum):
    ORGANIZATION_SETTINGS = "organization_settings"
    LABOR_POLICY = "labor_policy"
    EMPLOYEE = "employee"
    EMPLOYEE_CHANNEL = "employee_channel"
    TEAM = "team"
    TEAM_MEMBER = "team_member"
    SITE = "site"
    RESOURCE = "resource"
    SHIFT_WINDOW = "shift_window"
    CLEARANCE = "clearance"
    SCHEDULE_TEMPLATE = "schedule_template"
    SCHEDULE_ASSIGNMENT = "schedule_assignment"
    SCHEDULE_EXCEPTION = "schedule_exception"
    DUTY = "duty"
