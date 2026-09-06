"""Порты каналов и vendor-нейтральные DTO. Контракт — docs/shifts/channels.md."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol, runtime_checkable
from uuid import UUID

from src.db import enums as e


class ButtonAction(StrEnum):
    """Действия кнопок сообщений."""

    OFFER_ACCEPT = "offer_accept"
    OFFER_DECLINE = "offer_decline"
    CONFIRM_YES = "confirm_yes"
    CONFIRM_NO = "confirm_no"


@dataclass(frozen=True)
class Button:
    label: str
    action: ButtonAction
    target_id: UUID

    def __post_init__(self) -> None:
        if not 1 <= len(self.label) <= 40:
            raise ValueError("label кнопки: 1..40 символов")


@dataclass(frozen=True)
class OutboundMessage:
    text: str
    buttons: tuple[Button, ...] = ()
    silent: bool = False

    def __post_init__(self) -> None:
        if not 1 <= len(self.text) <= 4000:
            raise ValueError("text сообщения: 1..4000 символов")
        if len(self.buttons) > 4:
            raise ValueError("не больше 4 кнопок")


@dataclass(frozen=True)
class ProviderRef:
    provider: str
    external_id: str


class InboundKind(StrEnum):
    """Виды входящих событий мессенджера."""

    BUTTON = "button"
    LINK_CODE = "link_code"
    TEXT = "text"


@dataclass(frozen=True)
class InboundEvent:
    provider_event_id: str
    address: str
    kind: InboundKind
    action: ButtonAction | None = None
    target_id: UUID | None = None
    code: str | None = None


@dataclass(frozen=True)
class IvrScriptRequest:
    kind: e.IvrScript
    params: Mapping[str, object]
    ring_seconds: int
    target_id: UUID


class CallEventKind(StrEnum):
    """Виды событий звонка."""

    ANSWERED = "answered"
    DTMF = "dtmf"
    FINISHED = "finished"


@dataclass(frozen=True)
class CallEvent:
    provider_call_id: str
    provider_event_id: str
    kind: CallEventKind
    digit: str | None = None
    end_reason: e.CallEndReason | None = None
    duration_seconds: int | None = None
    cost_kopecks: int | None = None


class IvrSay(StrEnum):
    """Реплики голосового меню в ответ на событие."""

    ACCEPTED = "accepted"
    DECLINED = "declined"
    ALREADY_CLOSED = "already_closed"
    REPEAT = "repeat"
    GOODBYE = "goodbye"


@dataclass(frozen=True)
class IvrDecision:
    say: IvrSay
    hangup: bool = True
    extra: dict[str, str] = field(default_factory=dict)


@runtime_checkable
class MessengerPort(Protocol):
    """Мессенджер: отправка с кнопками и разбор входящего вебхука."""

    async def send(self, address: str, message: OutboundMessage) -> ProviderRef: ...

    def parse_update(self, raw: bytes, headers: Mapping[str, str]) -> InboundEvent | None: ...


@runtime_checkable
class VoicePort(Protocol):
    """Телефония: исходящий звонок по сценарию, события звонка, ответная реплика."""

    async def start_call(self, phone: str, script: IvrScriptRequest) -> ProviderRef: ...

    def parse_event(self, raw: bytes, headers: Mapping[str, str]) -> CallEvent: ...

    def reply(self, decision: IvrDecision) -> bytes: ...


@runtime_checkable
class EmailPort(Protocol):
    """Почта: письмо получателю."""

    async def send(self, address: str, subject: str, text: str, html: str | None = None) -> ProviderRef: ...
