"""Адаптер fake: in-memory, детерминированный. Используется в integration и e2e."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from uuid import UUID

from src.db import enums as e
from src.exceptions import WebhookUnauthorizedError
from src.services.channels.ports import (
    ButtonAction,
    CallEvent,
    CallEventKind,
    InboundEvent,
    InboundKind,
    IvrDecision,
    IvrScriptRequest,
    OutboundMessage,
    ProviderRef,
)

FAKE_SECRET_HEADER = "x-fake-secret"


@dataclass
class FakeMessenger:
    """Хранит отправленные сообщения; вебхук — JSON с полями события, подлинность по заголовку."""

    provider: str
    secret: str = "fake-secret"
    sent: list[tuple[str, OutboundMessage]] = field(default_factory=list)
    counter: int = 0

    async def send(self, address: str, message: OutboundMessage) -> ProviderRef:
        self.counter += 1
        self.sent.append((address, message))
        return ProviderRef(self.provider, f"{self.provider}-msg-{self.counter}")

    def parse_update(self, raw: bytes, headers: Mapping[str, str]) -> InboundEvent | None:
        if headers.get(FAKE_SECRET_HEADER) != self.secret:
            raise WebhookUnauthorizedError("fake messenger secret mismatch")
        data = json.loads(raw)
        kind = InboundKind(data["kind"])
        return InboundEvent(
            provider_event_id=str(data["event_id"]),
            address=str(data["address"]),
            kind=kind,
            action=ButtonAction(data["action"]) if data.get("action") else None,
            target_id=UUID(data["target_id"]) if data.get("target_id") else None,
            code=data.get("code"),
        )


@dataclass
class FakeVoice:
    """Хранит начатые звонки; события приходят JSON-вебхуком."""

    secret: str = "fake-secret"
    calls: list[tuple[str, IvrScriptRequest]] = field(default_factory=list)
    counter: int = 0

    async def start_call(self, phone: str, script: IvrScriptRequest) -> ProviderRef:
        self.counter += 1
        self.calls.append((phone, script))
        return ProviderRef(e.VoiceProvider.FAKE.value, f"fake-call-{self.counter}")

    def parse_event(self, raw: bytes, headers: Mapping[str, str]) -> CallEvent:
        if headers.get(FAKE_SECRET_HEADER) != self.secret:
            raise WebhookUnauthorizedError("fake voice secret mismatch")
        data = json.loads(raw)
        return CallEvent(
            provider_call_id=str(data["call_id"]),
            provider_event_id=str(data["event_id"]),
            kind=CallEventKind(data["kind"]),
            digit=data.get("digit"),
            end_reason=e.CallEndReason(data["end_reason"]) if data.get("end_reason") else None,
            duration_seconds=data.get("duration_seconds"),
            cost_kopecks=data.get("cost_kopecks"),
        )

    def reply(self, decision: IvrDecision) -> bytes:
        return json.dumps({"say": decision.say.value, "hangup": decision.hangup, **decision.extra}).encode()


@dataclass
class FakeEmail:
    """Хранит письма; провайдер `fake`."""

    sent: list[tuple[str, str, str]] = field(default_factory=list)
    counter: int = 0

    async def send(self, address: str, subject: str, text: str, html: str | None = None) -> ProviderRef:
        self.counter += 1
        self.sent.append((address, subject, text))
        return ProviderRef("fake", f"fake-mail-{self.counter}")
