"""TokenVerifier: JWKS-кэш, RS256 из списка, проверка iss/aud/exp; тексты ошибок без токена и claims."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
import jwt
from pydantic import BaseModel, ConfigDict

from sched_services.errors import SchedServicesError


class TokenInvalid(SchedServicesError):
    """Токен отсутствует, не разобран, не подписан доверенным ключом или не прошёл claims."""


class UpstreamUnavailable(SchedServicesError):
    """JWKS недоступен: сервис не смог проверить токен, а не установил его негодность."""


class TokenClaims(BaseModel):
    """Проверенные claims access-токена."""

    model_config = ConfigDict(extra="allow")

    sub: str
    iss: str
    aud: str | list[str]
    exp: int
    iat: int
    preferred_username: str | None = None
    organization: dict[str, Any] | list[str] | None = None


class TokenVerifier:
    """Один на процесс: кэш JWKS с TTL и защитой от штормов рефетча по неизвестному kid."""

    def __init__(
        self,
        *,
        jwks_url: str,
        issuer: str,
        audience: str,
        http: httpx.AsyncClient,
        jwks_ttl_seconds: int = 300,
        leeway_seconds: int = 60,
        algorithms: tuple[str, ...] = ("RS256",),
        min_refetch_interval_seconds: float = 5.0,
    ) -> None:
        self._jwks_url = jwks_url
        self._issuer = issuer
        self._audience = audience
        self._http = http
        self._ttl = jwks_ttl_seconds
        self._leeway = leeway_seconds
        self._algorithms = algorithms
        self._min_refetch = min_refetch_interval_seconds
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at = -1e9
        self._last_unknown_refetch = -1e9
        self._lock = asyncio.Lock()

    async def verify(self, token: str) -> TokenClaims:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise TokenInvalid("token header is not decodable") from exc
        if header.get("alg") not in self._algorithms:
            raise TokenInvalid("token algorithm is not allowed")
        kid = header.get("kid")
        if not isinstance(kid, str):
            raise TokenInvalid("token has no kid")
        key = await self._key_for(kid)
        try:
            payload = jwt.decode(
                token,
                key=key.key,
                algorithms=list(self._algorithms),
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": ["sub", "iss", "aud", "exp", "iat"]},
            )
        except jwt.PyJWTError as exc:
            raise TokenInvalid(
                f"{exc.__class__.__name__}: {exc}"
            ) from exc  # текст PyJWT называет claim, ПД не содержит
        return TokenClaims.model_validate(payload)

    async def _key_for(self, kid: str) -> jwt.PyJWK:
        async with self._lock:
            now = time.monotonic()
            if now - self._fetched_at > self._ttl:
                await self._fetch()
            elif kid not in self._keys:
                if now - self._last_unknown_refetch < self._min_refetch:
                    raise TokenInvalid("unknown key id")
                self._last_unknown_refetch = now
                await self._fetch()
            key = self._keys.get(kid)
            if key is None:
                raise TokenInvalid("unknown key id")
            return key

    async def _fetch(self) -> None:
        try:
            response = await self._http.get(self._jwks_url)
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise UpstreamUnavailable("JWKS fetch failed") from exc
        keys: dict[str, jwt.PyJWK] = {}
        for entry in data.get("keys", []):
            kid = entry.get("kid")
            if isinstance(kid, str) and entry.get("alg", "RS256") in self._algorithms:
                keys[kid] = jwt.PyJWK(entry)
        self._keys = keys
        self._fetched_at = time.monotonic()
