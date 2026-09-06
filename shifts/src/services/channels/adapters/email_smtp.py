"""SMTP-адаптер почты поверх aiosmtplib. Ошибки SDK → доменные; повторы транзиентных — через outbox."""

from __future__ import annotations

from email.message import EmailMessage

import aiosmtplib

from src.exceptions import ChannelRejectedError, ChannelUnavailableError
from src.services.channels.ports import ProviderRef


class SmtpEmailAdapter:
    """Одно письмо — одно соединение: объёмы малы, релей рядом."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        sender: str,
        start_tls: bool,
        timeout_seconds: float = 10.0,
    ) -> None:
        self._host = host
        self._port = port
        self._username = username or None
        self._password = password or None
        self._sender = sender
        self._start_tls = start_tls
        self._timeout = timeout_seconds

    async def send(self, address: str, subject: str, text: str, html: str | None = None) -> ProviderRef:
        message = EmailMessage()
        message["From"] = self._sender
        message["To"] = address
        message["Subject"] = subject
        message.set_content(text)
        if html:
            message.add_alternative(html, subtype="html")
        try:
            _, response = await aiosmtplib.send(
                message,
                hostname=self._host,
                port=self._port,
                username=self._username,
                password=self._password,
                start_tls=self._start_tls,
                timeout=self._timeout,
            )
        except aiosmtplib.SMTPRecipientsRefused as exc:
            raise ChannelRejectedError("recipient refused") from exc
        except (aiosmtplib.SMTPException, OSError) as exc:
            raise ChannelUnavailableError(exc.__class__.__name__) from exc
        return ProviderRef("smtp", response.split()[-1] if response else "sent")
