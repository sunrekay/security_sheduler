"""Доменные исключения библиотеки."""


class SchedServicesError(Exception):
    """Базовое исключение библиотеки."""


class ConfigError(SchedServicesError):
    """Ошибка конфигурации: падение на старте, не тихая деградация."""


class RedisUnavailable(SchedServicesError):
    """Redis недоступен или отвергает команду."""
