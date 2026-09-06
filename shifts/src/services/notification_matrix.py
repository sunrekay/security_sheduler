"""Матрица «вид × канал» и правило выбора канала. Контракт — docs/shifts/channels.md."""

from __future__ import annotations

from dataclasses import dataclass, field

from src.db import enums as e

MESSENGERS = (e.DeliveryChannel.TELEGRAM, e.DeliveryChannel.MAX)

ALLOWED: dict[e.NotificationKind, frozenset[e.DeliveryChannel]] = {
    e.NotificationKind.CONFIRMATION: frozenset({e.DeliveryChannel.INAPP, *MESSENGERS, e.DeliveryChannel.VOICE}),
    e.NotificationKind.OFFER: frozenset({*MESSENGERS, e.DeliveryChannel.VOICE}),
    e.NotificationKind.OFFER_CLOSED: frozenset(MESSENGERS),
    e.NotificationKind.SEAT_ASSIGNED: frozenset({e.DeliveryChannel.INAPP, *MESSENGERS}),
    e.NotificationKind.ESCALATION: frozenset({e.DeliveryChannel.INAPP, *MESSENGERS, e.DeliveryChannel.EMAIL}),
    e.NotificationKind.UNCONFIRMED: frozenset({e.DeliveryChannel.INAPP, *MESSENGERS, e.DeliveryChannel.EMAIL}),
    e.NotificationKind.SCHEDULE_CONFLICT: frozenset({e.DeliveryChannel.INAPP, e.DeliveryChannel.EMAIL}),
    e.NotificationKind.DIGEST: frozenset({e.DeliveryChannel.INAPP, e.DeliveryChannel.EMAIL}),
}

EMPLOYEE_KINDS = frozenset(
    {e.NotificationKind.CONFIRMATION, e.NotificationKind.OFFER, e.NotificationKind.SEAT_ASSIGNED}
)


@dataclass(frozen=True)
class Recipient:
    """Каналы получателя: логин даёт ленту, активные каналы — мессенджеры и почту, телефон — голос."""

    has_login: bool
    messengers: tuple[e.DeliveryChannel, ...] = field(default_factory=tuple)  # по возрастанию priority
    has_email: bool = False
    phone: str | None = None
    voice_enabled: bool = True

    @property
    def has_voice(self) -> bool:
        return bool(self.phone) and self.voice_enabled


def select_channels(
    kind: e.NotificationKind, recipient: Recipient, enabled: frozenset[e.DeliveryChannel]
) -> list[e.DeliveryChannel]:
    """Сотруднику — один первый доступный канал; ролям — все разрешённые каналы получателя."""
    allowed = ALLOWED[kind] & enabled
    ordered: list[e.DeliveryChannel] = []
    ordered.extend(ch for ch in recipient.messengers if ch in allowed)
    if e.DeliveryChannel.INAPP in allowed and recipient.has_login:
        ordered.append(e.DeliveryChannel.INAPP)
    if e.DeliveryChannel.EMAIL in allowed and recipient.has_email:
        ordered.append(e.DeliveryChannel.EMAIL)
    if e.DeliveryChannel.VOICE in allowed and recipient.has_voice:
        ordered.append(e.DeliveryChannel.VOICE)
    if kind in EMPLOYEE_KINDS:
        return ordered[:1]
    return ordered


def is_reachable(recipient: Recipient, enabled: frozenset[e.DeliveryChannel]) -> bool:
    """Достижим для автоматического поиска: есть хоть один канал для confirmation/offer."""
    return bool(select_channels(e.NotificationKind.CONFIRMATION, recipient, enabled))
