"""Реестр адаптеров: Enum → builder, ленивый импорт SDK. Смена провайдера — одна строка в composition."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sched_services import ConfigError
from src.db import enums as e
from src.services.channels.ports import EmailPort, MessengerPort, VoicePort


@dataclass(frozen=True)
class ChannelRegistry:
    """Собранные адаптеры процесса; отсутствующий канал — None."""

    email: EmailPort | None = None
    voice: VoicePort | None = None
    messengers: dict[e.DeliveryChannel, MessengerPort] | None = None

    def messenger(self, channel: e.DeliveryChannel) -> MessengerPort | None:
        return (self.messengers or {}).get(channel)


def _build_smtp(*, host: str, port: int, username: str, password: str, sender: str, start_tls: bool) -> EmailPort:
    from src.services.channels.adapters.email_smtp import SmtpEmailAdapter

    return SmtpEmailAdapter(
        host=host, port=port, username=username, password=password, sender=sender, start_tls=start_tls
    )


def _build_fake_voice() -> VoicePort:
    from src.services.channels.adapters.fake import FakeVoice

    return FakeVoice()


_VOICE_BUILDERS: dict[e.VoiceProvider, Callable[[], VoicePort]] = {e.VoiceProvider.FAKE: _build_fake_voice}


def build_channels(
    *,
    enabled: frozenset[e.DeliveryChannel],
    voice_provider: e.VoiceProvider,
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    smtp_from: str,
    smtp_starttls: bool,
    fake_email: bool = False,
) -> ChannelRegistry:
    """Плоские аргументы, не конфиг-объект: маппинг конфига на аргументы — в composition."""
    email: EmailPort | None = None
    if e.DeliveryChannel.EMAIL in enabled:
        if fake_email:
            from src.services.channels.adapters.fake import FakeEmail

            email = FakeEmail()
        else:
            if not smtp_from:
                raise ConfigError("канал email включён: нужен SMTP_FROM")
            email = _build_smtp(
                host=smtp_host,
                port=smtp_port,
                username=smtp_user,
                password=smtp_password,
                sender=smtp_from,
                start_tls=smtp_starttls,
            )
    builder = _VOICE_BUILDERS.get(voice_provider)
    if builder is None:
        raise ConfigError(f"неизвестный провайдер телефонии {voice_provider}")
    return ChannelRegistry(email=email, voice=builder(), messengers={})
