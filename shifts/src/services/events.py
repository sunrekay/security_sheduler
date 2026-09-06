"""Типы событий outbox — закрытый список из docs/shifts/events.md."""

from __future__ import annotations

from enum import StrEnum


class EventType(StrEnum):
    """event_type строк outbox."""

    NOTIFICATION_REQUESTED = "notification.requested"
    SEAT_ASSIGNED = "seat.assigned"
    CONFIRMATION_DUE = "confirmation.due"
    CONFIRMATION_DEADLINE = "confirmation.deadline"
    SEARCH_OPENED = "search.opened"
    SEARCH_MESSENGER_TIMEOUT = "search.messenger_timeout"
    SEARCH_VOICE_NEXT = "search.voice_next"
    SEARCH_VOICE_RETRY = "search.voice_retry"
    SEARCH_CUTOFF = "search.cutoff"
    SEARCH_FILLED = "search.filled"
    SEARCH_CLOSED = "search.closed"
    ESCALATION_RAISED = "escalation.raised"
    SEARCH_HORIZON_CHECK = "search.horizon_check"
    DIGEST_DAILY = "digest.daily"
    EMPLOYEE_STATUS_CHANGED = "employee.status_changed"


class Aggregate(StrEnum):
    """aggregate_type строк outbox."""

    SEAT = "seat"
    SEARCH = "search"
    NOTIFICATION = "notification"
    ORGANIZATION = "organization"
    EMPLOYEE = "employee"
