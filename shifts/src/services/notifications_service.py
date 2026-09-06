"""Создание уведомлений по матрице каналов, лента inapp. Доставка внешних каналов — worker через outbox."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sched_services import utc_now
from sched_services.observability import MetricsRecorder
from src.constants import MAX_PAGE_LIMIT
from src.db import dto, enums as e, models as m
from src.db.uow import ShiftsUnitOfWork
from src.exceptions import DomainValidationError, NotFoundError
from src.services.common import ADMIN_ROLES, Actor
from src.services.events import Aggregate, EventType
from src.services.notification_matrix import Recipient, select_channels
from src.services.templates import validate_params


class NotificationService:
    """Единственное место, где решается, по каким каналам уходит уведомление."""

    def __init__(self, metrics: MetricsRecorder, enabled: frozenset[e.DeliveryChannel]) -> None:
        self._metrics = metrics
        self.enabled = enabled

    async def recipient_for(self, uow: ShiftsUnitOfWork, employee: m.Employee) -> Recipient:
        channels = await uow.channels.active_for(employee.id)
        messengers = tuple(
            e.DeliveryChannel(ch.kind.value)
            for ch in channels
            if ch.kind in (e.ChannelKind.TELEGRAM, e.ChannelKind.MAX)
        )
        return Recipient(
            has_login=employee.idp_subject is not None,
            messengers=messengers,
            has_email=any(ch.kind is e.ChannelKind.EMAIL for ch in channels),
            phone=employee.phone,
            voice_enabled=employee.voice_enabled,
        )

    async def notify(
        self,
        uow: ShiftsUnitOfWork,
        *,
        kind: e.NotificationKind,
        employee: m.Employee,
        params: dict[str, Any],
        now: datetime | None = None,
    ) -> list[m.Notification]:
        """Лента создаётся сразу в статусе sent; внешние каналы — queued плюс событие outbox."""
        moment = now or utc_now()
        validate_params(params)
        recipient = await self.recipient_for(uow, employee)
        created: list[m.Notification] = []
        for channel in select_channels(kind, recipient, self.enabled):
            is_inapp = channel is e.DeliveryChannel.INAPP
            notification = await uow.notifications.create(
                dto.CreateNotificationDTO(
                    organization_id=employee.organization_id,
                    employee_id=employee.id,
                    kind=kind,
                    channel=channel,
                    template_params=params,
                    scheduled_at=moment,
                    status=e.NotificationStatus.SENT if is_inapp else e.NotificationStatus.QUEUED,
                    sent_at=moment if is_inapp else None,
                )
            )
            if not is_inapp:
                await uow.outbox.add(
                    EventType.NOTIFICATION_REQUESTED,
                    Aggregate.NOTIFICATION,
                    notification.id,
                    {"notification_id": str(notification.id)},
                    organization_id=employee.organization_id,
                )
            else:
                self._metrics.inc(
                    "shifts_notifications_total", {"kind": kind.value, "channel": channel.value, "outcome": "sent"}
                )
            created.append(notification)
        return created

    async def notify_roles(
        self,
        uow: ShiftsUnitOfWork,
        *,
        kind: e.NotificationKind,
        organization_id: UUID,
        params: dict[str, Any],
        commander_id: UUID | None = None,
        roles: tuple[e.EmployeeRole, ...] = ADMIN_ROLES,
        now: datetime | None = None,
    ) -> list[m.Notification]:
        """Администраторы организации плюс, если задан, командир ресурса."""
        recipients = {emp.id: emp for emp in await uow.employees.with_roles(organization_id, roles)}
        if commander_id is not None:
            commander = await uow.employees.get_by_id(commander_id)
            if commander is not None and commander.status is e.EmployeeStatus.ACTIVE:
                recipients[commander.id] = commander
        created: list[m.Notification] = []
        for employee in recipients.values():
            created.extend(await self.notify(uow, kind=kind, employee=employee, params=params, now=now))
        return created

    # ------------------------------------------------------------ лента

    async def feed(self, uow: ShiftsUnitOfWork, actor: Actor, *, unread_only: bool, limit: int) -> list[m.Notification]:
        if not 1 <= limit <= MAX_PAGE_LIMIT:
            raise DomainValidationError(f"limit вне диапазона 1..{MAX_PAGE_LIMIT}")
        items = await uow.notifications.feed(actor.employee_id, unread_only=unread_only, limit=limit)
        now = utc_now()
        # ORM-UPDATE синхронизирует загруженные объекты (synchronize_session), отдельного прохода не нужно
        await uow.notifications.mark_delivered([n.id for n in items if n.delivered_at is None], now)
        return items

    async def mark_read(self, uow: ShiftsUnitOfWork, actor: Actor, notification_id: UUID) -> m.Notification:
        notification = await uow.notifications.get_by_id(notification_id)
        if notification is None or notification.employee_id != actor.employee_id:
            raise NotFoundError("notification")
        if notification.read_at is None:
            now = utc_now()
            await uow.notifications.update(
                notification.id,
                dto.UpdateNotificationDTO(
                    read_at=now,
                    delivered_at=notification.delivered_at or now,
                    status=e.NotificationStatus.DELIVERED,
                ),
            )
        return notification
