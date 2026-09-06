"""Конфигурация сервиса: границы и запреты; порты и DTO каналов; адаптеры fake; реестр."""

import json

import pytest
from pydantic import SecretStr, ValidationError

from sched_services import ConfigError
from src.config import Settings
from src.db import enums as e
from src.exceptions import WebhookUnauthorizedError
from src.services.channels import ports
from src.services.channels.adapters.fake import FAKE_SECRET_HEADER, FakeEmail, FakeMessenger, FakeVoice
from src.services.channels.registry import build_channels

pytestmark = pytest.mark.unit

BASE = {
    "public_base_url": "http://localhost",
    "keycloak_base_url": "http://kc",
    "keycloak_admin_client_secret": SecretStr("x"),
    "keycloak_public_url": "",
}


def test_settings_defaults_and_channels():
    s = Settings(**BASE, channels_enabled="inapp,email", smtp_from="")
    assert s.channels == frozenset({e.DeliveryChannel.INAPP, e.DeliveryChannel.EMAIL})
    assert s.keycloak_issuer == "http://kc/realms/shifts" and s.keycloak_jwks_url.endswith("/certs")
    assert s.email_enabled is False
    assert Settings(**BASE, smtp_from="a@b.c").email_enabled is True


@pytest.mark.parametrize("value", ["inapp,telegram", "inapp,sms", "email"])
def test_settings_reject_deferred_or_unknown_channels(value):
    with pytest.raises(ValidationError):
        Settings(**BASE, channels_enabled=value)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("outbox_batch_size", 501),
        ("outbox_batch_size", 0),
        ("worker_concurrency", 65),
        ("keycloak_jwks_ttl_seconds", 59),
    ],
)
def test_settings_boundaries(field, value):
    with pytest.raises(ValidationError):
        Settings(**BASE, **{field: value})


def test_ports_dto_boundaries():
    with pytest.raises(ValueError, match="label"):
        ports.Button(label="x" * 41, action=ports.ButtonAction.CONFIRM_YES, target_id=__import__("uuid").uuid4())
    with pytest.raises(ValueError, match="4000"):
        ports.OutboundMessage(text="x" * 4001)
    ok = ports.Button(label="Да", action=ports.ButtonAction.CONFIRM_YES, target_id=__import__("uuid").uuid4())
    with pytest.raises(ValueError, match="4 кнопок"):
        ports.OutboundMessage(text="t", buttons=(ok,) * 5)
    assert ports.OutboundMessage(text="t", buttons=(ok,)).buttons[0].label == "Да"


async def test_fake_adapters_conform_to_ports():
    messenger, voice, email = FakeMessenger("telegram"), FakeVoice(), FakeEmail()
    assert (
        isinstance(messenger, ports.MessengerPort)
        and isinstance(voice, ports.VoicePort)
        and isinstance(email, ports.EmailPort)
    )
    ref = await messenger.send("chat-1", ports.OutboundMessage(text="hi"))
    assert ref.external_id == "telegram-msg-1"
    target = __import__("uuid").uuid4()
    event = messenger.parse_update(
        json.dumps(
            {"event_id": "1", "address": "chat-1", "kind": "button", "action": "confirm_yes", "target_id": str(target)}
        ).encode(),
        {FAKE_SECRET_HEADER: "fake-secret"},
    )
    assert event is not None and event.action is ports.ButtonAction.CONFIRM_YES and event.target_id == target
    link = messenger.parse_update(
        json.dumps({"event_id": "2", "address": "c", "kind": "link_code", "code": "123456"}).encode(),
        {FAKE_SECRET_HEADER: "fake-secret"},
    )
    assert link is not None and link.code == "123456"
    with pytest.raises(WebhookUnauthorizedError):
        messenger.parse_update(b"{}", {})
    call = await voice.start_call(
        "+79001234567", ports.IvrScriptRequest(kind=e.IvrScript.OFFER, params={}, ring_seconds=30, target_id=target)
    )
    assert call.external_id == "fake-call-1"
    evt = voice.parse_event(
        json.dumps(
            {"call_id": "c", "event_id": "e", "kind": "finished", "end_reason": "no_answer", "duration_seconds": 5}
        ).encode(),
        {FAKE_SECRET_HEADER: "fake-secret"},
    )
    assert evt.end_reason is e.CallEndReason.NO_ANSWER and evt.digit is None
    dtmf = voice.parse_event(
        json.dumps({"call_id": "c", "event_id": "e2", "kind": "dtmf", "digit": "1"}).encode(),
        {FAKE_SECRET_HEADER: "fake-secret"},
    )
    assert dtmf.digit == "1"
    with pytest.raises(WebhookUnauthorizedError):
        voice.parse_event(b"{}", {})
    assert json.loads(voice.reply(ports.IvrDecision(say=ports.IvrSay.ACCEPTED)))["say"] == "accepted"
    mail = await email.send("a@b.c", "s", "t")
    assert mail.external_id == "fake-mail-1" and email.sent[0][1] == "s"


def test_registry_builds_and_validates():
    reg = build_channels(
        enabled=frozenset({e.DeliveryChannel.INAPP, e.DeliveryChannel.EMAIL}),
        voice_provider=e.VoiceProvider.FAKE,
        smtp_host="h",
        smtp_port=25,
        smtp_user="",
        smtp_password="",
        smtp_from="",
        smtp_starttls=False,
        fake_email=True,
    )
    assert (
        isinstance(reg.email, FakeEmail) and reg.voice is not None and reg.messenger(e.DeliveryChannel.TELEGRAM) is None
    )
    with pytest.raises(ConfigError, match="SMTP_FROM"):
        build_channels(
            enabled=frozenset({e.DeliveryChannel.EMAIL}),
            voice_provider=e.VoiceProvider.FAKE,
            smtp_host="h",
            smtp_port=25,
            smtp_user="",
            smtp_password="",
            smtp_from="",
            smtp_starttls=False,
        )
    real = build_channels(
        enabled=frozenset({e.DeliveryChannel.EMAIL}),
        voice_provider=e.VoiceProvider.FAKE,
        smtp_host="h",
        smtp_port=25,
        smtp_user="u",
        smtp_password="p",
        smtp_from="a@b.c",
        smtp_starttls=True,
    )
    assert real.email is not None and not isinstance(real.email, FakeEmail)
    no_email = build_channels(
        enabled=frozenset({e.DeliveryChannel.INAPP}),
        voice_provider=e.VoiceProvider.FAKE,
        smtp_host="h",
        smtp_port=25,
        smtp_user="",
        smtp_password="",
        smtp_from="",
        smtp_starttls=False,
    )
    assert no_email.email is None
    with pytest.raises(ConfigError, match="провайдер"):
        build_channels(
            enabled=frozenset(),
            voice_provider="nope",
            smtp_host="h",
            smtp_port=25,
            smtp_user="",
            smtp_password="",
            smtp_from="",
            smtp_starttls=False,
        )  # type: ignore[arg-type]
