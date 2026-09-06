"""Шаблоны графика: цикл токенов с якорной датой; окна смен в UTC из местного времени объекта."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.exceptions import DomainValidationError

OFF_DAY = "-"
MIN_CYCLE = 2
MAX_CYCLE = 31


def validate_cycle(cycle: list[str], window_codes: set[str] | None = None) -> None:
    if not MIN_CYCLE <= len(cycle) <= MAX_CYCLE:
        raise DomainValidationError(f"длина цикла шаблона должна быть от {MIN_CYCLE} до {MAX_CYCLE}")
    if all(token == OFF_DAY for token in cycle):
        raise DomainValidationError("цикл шаблона не содержит рабочих дней")
    if window_codes is not None:
        unknown = sorted({t for t in cycle if t != OFF_DAY and t not in window_codes})
        if unknown:
            raise DomainValidationError(f"токены шаблона без окна у ресурса: {', '.join(unknown)}")


def token_for(cycle: list[str], anchor_date: date, day: date) -> str:
    return cycle[(day - anchor_date).days % len(cycle)]


def day_token(cycle: list[str], anchor_date: date, day: date, overrides: Mapping[date, str | None]) -> str:
    """Токен дня: точечное исключение назначения важнее цикла, None в нём означает выходной (ADR 0024)."""
    if day in overrides:
        return overrides[day] or OFF_DAY
    return token_for(cycle, anchor_date, day)


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise DomainValidationError(f"неизвестный часовой пояс {name}") from exc


def window_bounds(day: date, starts_local: time, duration_minutes: int, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Начало — местное время объекта в UTC; конец — начало плюс длительность, ночная смена переходит полночь."""
    starts_at = datetime.combine(day, starts_local, tzinfo=tz).astimezone(UTC)
    return starts_at, starts_at + timedelta(minutes=duration_minutes)


def local_date(moment: datetime, tz: ZoneInfo) -> date:
    return moment.astimezone(tz).date()


def week_bounds(moment: datetime, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Календарная неделя пн–вс в часовом поясе организации, в UTC."""
    local = moment.astimezone(tz)
    monday = (local - timedelta(days=local.weekday())).date()
    start = datetime.combine(monday, time(0, 0), tzinfo=tz).astimezone(UTC)
    end = datetime.combine(monday + timedelta(days=7), time(0, 0), tzinfo=tz).astimezone(UTC)
    return start, end


def in_quiet_hours(moment: datetime, start: time, end: time, tz: ZoneInfo) -> bool:
    """Окно тихих часов может переходить через полночь: 22:00–07:00."""
    now_local = moment.astimezone(tz).time()
    if start <= end:
        return start <= now_local < end
    return now_local >= start or now_local < end


def night_minutes(
    starts_at: datetime, ends_at: datetime, tz: ZoneInfo, *, night_start: int = 22, night_end: int = 6
) -> int:
    """Пересечение смены с ночным временем 22:00–06:00 по местному времени объекта, в минутах."""
    total = 0
    day = starts_at.astimezone(tz).date() - timedelta(days=1)
    last_day = ends_at.astimezone(tz).date()
    while day <= last_day:
        night_from = datetime.combine(day, time(night_start, 0), tzinfo=tz)
        night_to = datetime.combine(day + timedelta(days=1), time(night_end, 0), tzinfo=tz)
        overlap = min(ends_at, night_to.astimezone(UTC)) - max(starts_at, night_from.astimezone(UTC))
        if overlap > timedelta(0):
            total += int(overlap.total_seconds() // 60)
        day += timedelta(days=1)
    return total
