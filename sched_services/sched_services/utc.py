"""Единый источник времени: timezone-aware UTC, мокается подменой одного символа."""

from datetime import UTC, datetime


def utc_now() -> datetime:
    return datetime.now(UTC)
