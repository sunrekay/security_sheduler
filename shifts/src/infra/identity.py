"""Порт администрирования идентичности и адаптер Admin API Keycloak 26 (Organizations)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable
from uuid import uuid4

import httpx

from src.exceptions import AlreadyExistsError, DomainValidationError, UpstreamUnavailableError

MEMBERS_PAGE = 100  # страница Admin API при чтении состава организации


@runtime_checkable
class IdentityAdminPort(Protocol):
    """Что сервису нужно от IdP: пользователи с паролем, включение/отключение, организации и их состав."""

    async def create_user(self, username: str, password: str) -> str: ...

    async def find_user(self, username: str) -> str | None: ...

    async def set_password(self, subject: str, password: str) -> None: ...

    async def set_enabled(self, subject: str, enabled: bool) -> None: ...

    async def create_organization(self, alias: str, name: str) -> str: ...

    async def list_members(self, organization_ref: str) -> set[str]: ...

    async def add_member(self, organization_ref: str, subject: str) -> None: ...


@dataclass
class FakeIdentityAdmin:
    """In-memory IdP для тестов: детерминированные subject'ы."""

    users: dict[str, str] = field(default_factory=dict)  # username → subject
    enabled: dict[str, bool] = field(default_factory=dict)
    passwords: dict[str, str] = field(default_factory=dict)
    organizations: dict[str, str] = field(default_factory=dict)
    members: dict[str, set[str]] = field(default_factory=dict)

    async def create_user(self, username: str, password: str) -> str:
        if username in self.users:
            raise AlreadyExistsError("username exists", details={"field": "login"})
        subject = uuid4().hex
        self.users[username] = subject
        self.enabled[subject] = True
        self.passwords[subject] = password
        return subject

    async def list_members(self, organization_ref: str) -> set[str]:
        return set(self.members.get(organization_ref, set()))

    async def add_member(self, organization_ref: str, subject: str) -> None:
        self.members.setdefault(organization_ref, set()).add(subject)

    async def find_user(self, username: str) -> str | None:
        return self.users.get(username)

    async def set_password(self, subject: str, password: str) -> None:
        self.passwords[subject] = password

    async def set_enabled(self, subject: str, enabled: bool) -> None:
        self.enabled[subject] = enabled

    async def create_organization(self, alias: str, name: str) -> str:
        org_id = uuid4().hex
        self.organizations[alias] = f"{org_id}:{name}"
        return org_id


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:200]
    return str(body.get("error_description") or body.get("errorMessage") or body.get("error") or "")[:200]


class KeycloakAdminClient:
    """Admin API Keycloak: client credentials, кэш токена, ошибки транспорта → UpstreamUnavailable."""

    def __init__(
        self, *, http: httpx.AsyncClient, base_url: str, realm: str, client_id: str, client_secret: str
    ) -> None:
        self._http = http
        self._base = base_url.rstrip("/")
        self._realm = realm
        self._client_id = client_id
        self._client_secret = client_secret
        self._token: str | None = None
        self._token_expires_at = 0.0

    @property
    def _admin(self) -> str:
        return f"{self._base}/admin/realms/{self._realm}"

    async def _access_token(self) -> str:
        if self._token and time.monotonic() < self._token_expires_at - 30:
            return self._token
        try:
            response = await self._http.post(
                f"{self._base}/realms/{self._realm}/protocol/openid-connect/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                },
            )
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise UpstreamUnavailableError("keycloak token endpoint") from exc
        self._token = str(data["access_token"])
        self._token_expires_at = time.monotonic() + float(data.get("expires_in", 60))
        return self._token

    async def _request(self, method: str, path: str, **kwargs: object) -> httpx.Response:
        token = await self._access_token()
        headers = {"Authorization": f"Bearer {token}"}
        try:
            response = await self._http.request(method, f"{self._admin}{path}", headers=headers, **kwargs)  # type: ignore[arg-type]  # kwargs httpx
        except httpx.HTTPError as exc:
            raise UpstreamUnavailableError("keycloak admin api") from exc
        if response.status_code == httpx.codes.CONFLICT:
            raise AlreadyExistsError("keycloak object exists", details={"field": "login"})
        if response.status_code == httpx.codes.BAD_REQUEST:
            reason = _error_message(response)
            raise DomainValidationError("keycloak отклонил запрос", details={"reason": reason})
        if response.status_code >= httpx.codes.INTERNAL_SERVER_ERROR or response.status_code in (401, 403):
            raise UpstreamUnavailableError(f"keycloak admin api {response.status_code}")
        return response

    async def create_user(self, username: str, password: str) -> str:
        # пароль постоянный и без required actions: при входе Keycloak не требует ни смены пароля, ни анкеты
        payload = {
            "username": username,
            "enabled": True,
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        }
        response = await self._request("POST", "/users", json=payload)
        location = response.headers.get("Location", "")
        subject = location.rstrip("/").rsplit("/", 1)[-1]
        if not subject:
            raise UpstreamUnavailableError("keycloak did not return user id")
        return subject

    async def find_user(self, username: str) -> str | None:
        response = await self._request("GET", "/users", params={"username": username, "exact": "true"})
        users = response.json()
        return str(users[0]["id"]) if users else None

    async def set_password(self, subject: str, password: str) -> None:
        await self._request(
            "PUT",
            f"/users/{subject}/reset-password",
            json={"type": "password", "value": password, "temporary": False},
        )

    async def set_enabled(self, subject: str, enabled: bool) -> None:
        await self._request("PUT", f"/users/{subject}", json={"enabled": enabled})

    async def create_organization(self, alias: str, name: str) -> str:
        response = await self._request(
            "POST", "/organizations", json={"name": name, "alias": alias, "domains": [{"name": f"{alias}.local"}]}
        )
        location = response.headers.get("Location", "")
        org_id = location.rstrip("/").rsplit("/", 1)[-1]
        if not org_id:
            raise UpstreamUnavailableError("keycloak did not return organization id")
        return org_id

    async def list_members(self, organization_ref: str) -> set[str]:
        subjects: set[str] = set()
        first = 0
        while True:
            response = await self._request(
                "GET", f"/organizations/{organization_ref}/members", params={"first": first, "max": MEMBERS_PAGE}
            )
            page = response.json()
            subjects.update(str(member["id"]) for member in page)
            if len(page) < MEMBERS_PAGE:
                return subjects
            first += MEMBERS_PAGE

    async def add_member(self, organization_ref: str, subject: str) -> None:
        # Keycloak 26: членство в организации требует manage-realm — вызывается только клиентом provisioning
        await self._request("POST", f"/organizations/{organization_ref}/members", json=subject)
