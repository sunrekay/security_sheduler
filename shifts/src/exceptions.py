"""Доменная иерархия исключений. Сервисы кидают домен; единый маппинг на HTTP — api/exception_handlers.py."""

from __future__ import annotations

from typing import Any


class ShiftsError(Exception):
    """Базовое исключение сервиса."""

    code = "INTERNAL"

    def __init__(self, message: str = "", *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message or self.__class__.__name__)
        self.message = message or self.__class__.__name__
        self.details = details or {}


class DomainValidationError(ShiftsError):
    """Нарушено доменное правило: токен шаблона без окна, обязательный комментарий и т.п."""

    code = "DOMAIN_VALIDATION"


class ForbiddenError(ShiftsError):
    """Роль или область не позволяет."""

    code = "FORBIDDEN"


class NotFoundError(ShiftsError):
    """Сущность не существует или принадлежит другой организации."""

    code = "NOT_FOUND"

    def __init__(self, entity: str, message: str = "") -> None:
        super().__init__(message or f"{entity} не найден")
        self.code = f"{entity.upper()}_NOT_FOUND"


class SeatStateConflictError(ShiftsError):
    """Статус места не допускает операцию либо base_version_no устарел."""

    code = "SEAT_STATE_CONFLICT"


class SeatTakenError(ShiftsError):
    """Место уже занято другим сотрудником."""

    code = "SEAT_TAKEN"


class SearchActiveError(ShiftsError):
    """У места уже есть активный поиск."""

    code = "SEARCH_ACTIVE"


class AlreadyExistsError(ShiftsError):
    """Нарушение уникальности."""

    code = "ALREADY_EXISTS"


class RuleBlockedError(ShiftsError):
    """Назначение нарушает правило в режиме block."""

    code = "RULE_BLOCKED"


class NotEligibleError(ShiftsError):
    """Сотрудник не проходит фильтры."""

    code = "NOT_ELIGIBLE"


class LoginExistsError(ShiftsError):
    """У сотрудника уже есть логин."""

    code = "LOGIN_EXISTS"


class RateLimitedError(ShiftsError):
    """Превышен лимит частоты."""

    code = "RATE_LIMITED"

    def __init__(self, message: str = "", *, retry_after: int = 60) -> None:
        super().__init__(message, details={"retry_after": retry_after})
        self.retry_after = retry_after


class WebhookUnauthorizedError(ShiftsError):
    """Не прошла проверка подлинности вебхука."""

    code = "WEBHOOK_UNAUTHORIZED"


class UpstreamUnavailableError(ShiftsError):
    """Keycloak (JWKS или Admin API) недоступен."""

    code = "UPSTREAM_UNAVAILABLE"


class ServiceUnavailableError(ShiftsError):
    """PostgreSQL или Redis недоступны."""

    code = "SERVICE_UNAVAILABLE"


class ChannelUnavailableError(ShiftsError):
    """Провайдер канала временно недоступен: повтор через outbox."""

    code = "CHANNEL_UNAVAILABLE"


class ChannelRejectedError(ShiftsError):
    """Провайдер канала отверг сообщение навсегда: без повтора."""

    code = "CHANNEL_REJECTED"
