"""RedisManager: соединение, лимит частоты (скользящее окно, Lua) и блокировки (Lua release/extend)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import cached_property, wraps
from typing import Any
from uuid import uuid4

import redis.asyncio as aioredis
from redis.exceptions import RedisError

from sched_services.errors import RedisUnavailable

_RATE_LIMIT_LUA = """
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local t = redis.call('TIME')
local now_ms = t[1] * 1000 + math.floor(t[2] / 1000)
redis.call('ZREMRANGEBYSCORE', key, 0, now_ms - window_ms)
local count = redis.call('ZCARD', key)
if count < limit then
  redis.call('ZADD', key, now_ms, now_ms .. '-' .. ARGV[3])
  redis.call('PEXPIRE', key, window_ms)
  return 1
end
return 0
"""
_RELEASE_LUA = "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) else return 0 end"
_EXTEND_LUA = (
    "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('PEXPIRE', KEYS[1], ARGV[2]) else return 0 end"
)


def _wrap_errors[**P, R](fn: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    """Ошибки клиента → доменное RedisUnavailable: сервисный слой не знает про SDK."""

    @wraps(fn)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await fn(*args, **kwargs)
        except (RedisError, OSError) as exc:
            raise RedisUnavailable(str(exc.__class__.__name__)) from exc

    return wrapper


class RateLimiter:
    """Скользящее окно: не больше limit событий за window_seconds на ключ."""

    def __init__(self, client: aioredis.Redis) -> None:
        self._script = client.register_script(_RATE_LIMIT_LUA)

    @_wrap_errors
    async def allow(self, key: str, *, limit: int, window_seconds: int) -> bool:
        if limit < 1 or window_seconds < 1:
            raise ValueError("limit и window_seconds должны быть положительными")
        result = await self._script(keys=[key], args=[limit, window_seconds * 1000, uuid4().hex])
        return int(result) == 1


class LockManager:
    """Блокировка с токеном владельца; освобождение и продление — атомарные Lua."""

    def __init__(self, client: aioredis.Redis) -> None:
        self._client = client
        self._release = client.register_script(_RELEASE_LUA)
        self._extend = client.register_script(_EXTEND_LUA)

    @_wrap_errors
    async def acquire(self, key: str, *, ttl_seconds: int) -> str | None:
        token = uuid4().hex
        acquired = await self._client.set(key, token, nx=True, px=ttl_seconds * 1000)
        return token if acquired else None

    @_wrap_errors
    async def release(self, key: str, token: str) -> bool:
        return int(await self._release(keys=[key], args=[token])) == 1

    @_wrap_errors
    async def extend(self, key: str, token: str, *, ttl_seconds: int) -> bool:
        return int(await self._extend(keys=[key], args=[token, ttl_seconds * 1000])) == 1


class RedisManager:
    """Фасад над одним клиентом; helpers — cached_property."""

    def __init__(
        self,
        url: str,
        *,
        ssl_ca_certs: str | None = None,
        ssl_certfile: str | None = None,
        ssl_keyfile: str | None = None,
        socket_timeout_seconds: float = 2.0,
    ) -> None:
        kwargs: dict[str, Any] = {
            "decode_responses": True,
            "socket_timeout": socket_timeout_seconds,
            "socket_connect_timeout": socket_timeout_seconds,
        }
        if ssl_ca_certs:
            kwargs.update(ssl_ca_certs=ssl_ca_certs, ssl_certfile=ssl_certfile, ssl_keyfile=ssl_keyfile)
        self._client: aioredis.Redis = aioredis.from_url(url, **kwargs)

    @property
    def client(self) -> aioredis.Redis:
        return self._client

    @cached_property
    def rate_limit(self) -> RateLimiter:
        return RateLimiter(self._client)

    @cached_property
    def lock(self) -> LockManager:
        return LockManager(self._client)

    async def ping(self) -> bool:
        try:
            return bool(await self._client.ping())
        except (RedisError, OSError):
            return False

    async def aclose(self) -> None:
        await self._client.aclose()
