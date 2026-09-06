"""Обработчики событий outbox: идемпотентны по состоянию агрегата; каждый — своя транзакция в контексте организации."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from datetime import date
from uuid import UUID

from sched_services import utc_now
from sched_services.observability import log_fields
from src.composition import AppContainer
from src.db import dto, enums as e, models as m
from src.db.uow import ShiftsUnitOfWork
from src.exceptions import ChannelRejectedError, ChannelUnavailableError, ShiftsError
from src.services.events import EventType
from src.services.templates import render

log = logging.getLogger("shifts.worker")

Handler = Callable[[AppContainer, ShiftsUnitOfWork, dict[str, object]], Awaitable[None]]


class UnknownEventError(ShiftsError):
    """Незнакомый event_type: старая версия worker оставляет строку необработанной."""

    code = "UNKNOWN_EVENT"


def _uuid(payload: dict[str, object], key: str) -> UUID:
    return UUID(str(payload[key]))


async def notification_requested(container: AppContainer, uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    notification = await uow.notifications.get_by_id(_uuid(payload, "notification_id"))
    if notification is None or notification.status not in (e.NotificationStatus.QUEUED, e.NotificationStatus.SENDING):
        return
    employee = await uow.employees.get_by_id(notification.employee_id)
    assert employee is not None  # noqa: S101  # FK
    now = utc_now()
    # статус sending не пишем до отправки: строка осталась бы заблокирована для учёта попытки в отдельной транзакции
    started = time.perf_counter()
    try:
        provider_ref = await _deliver(container, uow, notification, employee)
    except ChannelRejectedError as exc:
        await uow.notifications.update(
            notification.id,
            dto.UpdateNotificationDTO(
                status=e.NotificationStatus.FAILED, attempts=notification.attempts + 1, last_error=exc.code
            ),
        )
        container.metrics.inc(
            "shifts_notifications_total",
            {"kind": notification.kind.value, "channel": notification.channel.value, "outcome": "failed"},
        )
        return
    except ChannelUnavailableError:
        # транзакция обработчика откатится вместе с событием; счётчик попыток пишем отдельной транзакцией
        async with container.uow(notification.organization_id) as side:
            await side.notifications.update(
                notification.id,
                dto.UpdateNotificationDTO(status=e.NotificationStatus.QUEUED, attempts=notification.attempts + 1),
            )
        raise
    finally:
        container.metrics.observe(
            "shifts_notification_send_duration_seconds",
            time.perf_counter() - started,
            {"channel": notification.channel.value},
        )
    await uow.notifications.update(
        notification.id,
        dto.UpdateNotificationDTO(
            status=e.NotificationStatus.SENT, sent_at=now, provider_ref=provider_ref, attempts=notification.attempts + 1
        ),
    )
    container.metrics.inc(
        "shifts_notifications_total",
        {"kind": notification.kind.value, "channel": notification.channel.value, "outcome": "sent"},
    )


async def _deliver(
    container: AppContainer, uow: ShiftsUnitOfWork, notification: m.Notification, employee: m.Employee
) -> str:
    subject, text = render(notification.kind, notification.template_params)
    if notification.channel is e.DeliveryChannel.EMAIL:
        port = container.channels.email
        if port is None:
            raise ChannelRejectedError("канал email не собран в этом процессе")
        channel = await uow.channels.find_one(employee_id=employee.id, kind=e.ChannelKind.EMAIL, is_active=True)
        if channel is None:
            raise ChannelRejectedError("у сотрудника нет почты")
        ref = await port.send(channel.address, subject, text)
        return ref.external_id
    raise ChannelRejectedError(f"канал {notification.channel.value} доступен с B-3/B-4")


async def seat_assigned(container: AppContainer, uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    await container.outreach.on_seat_assigned(uow, _uuid(payload, "seat_id"), _uuid(payload, "seat_version_id"))


async def confirmation_due(container: AppContainer, uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    await container.outreach.on_confirmation_due(
        uow, _uuid(payload, "seat_id"), _uuid(payload, "seat_version_id"), int(str(payload.get("attempt_no", 1)))
    )


async def confirmation_deadline(container: AppContainer, uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    await container.outreach.on_confirmation_deadline(uow, _uuid(payload, "seat_id"), _uuid(payload, "seat_version_id"))


async def search_opened(container: AppContainer, uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    await container.outreach.on_search_opened(uow, _uuid(payload, "search_id"))


async def search_cutoff(container: AppContainer, uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    await container.outreach.on_search_cutoff(uow, _uuid(payload, "search_id"))


async def search_filled(container: AppContainer, uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    await container.outreach.on_search_filled(uow, _uuid(payload, "search_id"))


async def search_closed(container: AppContainer, uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    await container.outreach.on_search_closed(uow, _uuid(payload, "search_id"))


async def escalation_raised(container: AppContainer, uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    await container.outreach.on_escalation_raised(uow, _uuid(payload, "search_id"))


async def horizon_check(container: AppContainer, uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    await container.outreach.on_horizon_check(uow, _uuid(payload, "organization_id"))


async def digest_daily(container: AppContainer, uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    await container.outreach.on_daily_digest(
        uow, _uuid(payload, "organization_id"), date.fromisoformat(str(payload["digest_date"]))
    )


async def employee_status_changed(container: AppContainer, uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    await container.tenancy.on_status_changed(
        uow, _uuid(payload, "employee_id"), e.EmployeeStatus(str(payload["status"]))
    )


async def deferred(_container: AppContainer, _uow: ShiftsUnitOfWork, payload: dict[str, object]) -> None:
    """Этапы messenger/voice приходят с B-3, B-4: событие обработано без действия."""
    log.info("deferred event ignored", extra=log_fields(event="deferred", payload_keys=sorted(payload)))


HANDLERS: dict[str, Handler] = {
    EventType.NOTIFICATION_REQUESTED: notification_requested,
    EventType.SEAT_ASSIGNED: seat_assigned,
    EventType.CONFIRMATION_DUE: confirmation_due,
    EventType.CONFIRMATION_DEADLINE: confirmation_deadline,
    EventType.SEARCH_OPENED: search_opened,
    EventType.SEARCH_MESSENGER_TIMEOUT: deferred,
    EventType.SEARCH_VOICE_NEXT: deferred,
    EventType.SEARCH_VOICE_RETRY: deferred,
    EventType.SEARCH_CUTOFF: search_cutoff,
    EventType.SEARCH_FILLED: search_filled,
    EventType.SEARCH_CLOSED: search_closed,
    EventType.ESCALATION_RAISED: escalation_raised,
    EventType.SEARCH_HORIZON_CHECK: horizon_check,
    EventType.DIGEST_DAILY: digest_daily,
    EventType.EMPLOYEE_STATUS_CHANGED: employee_status_changed,
}
