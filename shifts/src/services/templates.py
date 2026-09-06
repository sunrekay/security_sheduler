"""Тексты уведомлений по паре «вид, канал». В базе тексты не хранятся: собираются из template_params."""

from __future__ import annotations

from typing import Any

from src.db import enums as e

_SUBJECTS: dict[e.NotificationKind, str] = {
    e.NotificationKind.CONFIRMATION: "Подтвердите смену {duty_date_local} {starts_local}, {site_name}",
    e.NotificationKind.OFFER: "Открыта смена {duty_date_local} {starts_local}, {site_name}",
    e.NotificationKind.OFFER_CLOSED: "Место уже закрыто: {duty_date_local} {starts_local}, {site_name}",
    e.NotificationKind.SEAT_ASSIGNED: "Вы назначены на смену {duty_date_local} {starts_local}, {site_name}",
    e.NotificationKind.ESCALATION: "Не закрыто место: {duty_date_local} {starts_local}, {site_name}",
    e.NotificationKind.UNCONFIRMED: "Сотрудник не подтвердил смену {duty_date_local} {starts_local}, {site_name}",
    e.NotificationKind.SCHEDULE_CONFLICT: "Конфликт шаблона: {resource_name}, {duty_date_local}",
    e.NotificationKind.DIGEST: "Сводка за {digest_date}",
}

_BODIES: dict[e.NotificationKind, str] = {
    e.NotificationKind.CONFIRMATION: (
        "Завтра у вас смена на объекте {site_name}, {resource_name}, с {starts_local}, {duration_hours} часов. "
        "Подтвердите выход или сообщите, что не сможете."
    ),
    e.NotificationKind.OFFER: (
        "Открыта смена {duty_date_local} с {starts_local} на объекте {site_name}, {resource_name}, "
        "{duration_hours} часов. Готовы выйти?"
    ),
    e.NotificationKind.OFFER_CLOSED: "Место на смену {duty_date_local} {starts_local}, {site_name} уже закрыто.",
    e.NotificationKind.SEAT_ASSIGNED: (
        "Вы назначены на смену {duty_date_local} с {starts_local} на объекте {site_name}, {resource_name}."
    ),
    e.NotificationKind.ESCALATION: (
        "Автоматический поиск не закрыл место {duty_date_local} {starts_local}, {site_name}, {resource_name}. "
        "Требуется назначение вручную."
    ),
    e.NotificationKind.UNCONFIRMED: (
        "Сотрудник не ответил на подтверждение смены {duty_date_local} {starts_local}, {site_name}, {resource_name}."
    ),
    e.NotificationKind.SCHEDULE_CONFLICT: (
        "На {duty_date_local} у ресурса {resource_name} сотрудников по шаблонам больше, чем мест в наряде."
    ),
    e.NotificationKind.DIGEST: "Сводка организации за {digest_date} доступна в интерфейсе.",
}

_ALLOWED_PARAMS = frozenset(
    {
        "site_name",
        "resource_name",
        "starts_local",
        "ends_local",
        "duration_hours",
        "duty_date_local",
        "seat_id",
        "search_id",
        "offer_id",
        "confirmation_id",
        "candidates_summary",
        "search_active",
        "digest_date",
    }
)


def validate_params(params: dict[str, Any]) -> dict[str, Any]:
    unknown = set(params) - _ALLOWED_PARAMS
    if unknown:
        raise ValueError(f"недопустимые ключи template_params: {sorted(unknown)}")
    return params


class _Safe(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return f"{{{key}}}"


def render(kind: e.NotificationKind, params: dict[str, Any]) -> tuple[str, str]:
    """(тема, текст): недостающие параметры остаются плейсхолдерами, а не падают."""
    safe = _Safe(params)
    return _SUBJECTS[kind].format_map(safe), _BODIES[kind].format_map(safe)
