"""Адаптер Admin API Keycloak против httpx.MockTransport: граница чужого сервиса."""

import json

import httpx
import pytest

from src.exceptions import AlreadyExistsError, DomainValidationError, UpstreamUnavailableError
from src.infra.identity import FakeIdentityAdmin, KeycloakAdminClient

pytestmark = pytest.mark.unit


class KeycloakDouble:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.token_status = 200
        self.user_status = 201
        self.org_status = 201
        self.location = True
        self.user_error_json = True

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((request.method, path))
        if path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(self.token_status, json={"access_token": "t", "expires_in": 300})
        if path.endswith("/users") and request.method == "POST":
            headers = {"Location": f"{request.url}/user-1"} if self.location else {}
            if self.user_status == 400 and self.user_error_json:
                return httpx.Response(400, json={"errorMessage": "Password policy not met"})
            return httpx.Response(
                self.user_status, headers=headers, text="Bad Request" if self.user_status == 400 else ""
            )
        if path.endswith("/users") and request.method == "GET":
            return httpx.Response(
                200, json=[{"id": "user-9"}] if request.url.params.get("username") == "zarya.known" else []
            )
        if "/organizations/" in path and path.endswith("/members") and request.method == "GET":
            first = int(request.url.params.get("first", "0"))
            page = [{"id": f"m{i}"} for i in range(100)] if first == 0 else [{"id": "user-1"}]
            return httpx.Response(200, json=page)
        if "/organizations/" in path and path.endswith("/members"):
            return httpx.Response(201)
        if path.endswith("/organizations") and request.method == "POST":
            headers = {"Location": f"{request.url}/org-1"} if self.location else {}
            return httpx.Response(self.org_status, headers=headers)
        if "/reset-password" in path or request.method == "PUT":
            return httpx.Response(204)
        return httpx.Response(404)


@pytest.fixture
def kc() -> tuple[KeycloakDouble, KeycloakAdminClient]:
    double = KeycloakDouble()
    client = KeycloakAdminClient(
        http=httpx.AsyncClient(transport=httpx.MockTransport(double.handler)),
        base_url="https://kc.test/",
        realm="shifts",
        client_id="shifts-admin",
        client_secret="secret",
    )
    return double, client


async def test_create_user_membership_and_token_cache(kc):
    double, client = kc
    subject = await client.create_user("zarya.ivanov", "Temp1234")
    assert subject == "user-1"
    await client.add_member("org-1", subject)
    members = await client.list_members("org-1")
    assert len(members) == 101 and "user-1" in members  # две страницы по MEMBERS_PAGE
    await client.set_password(subject, "Temp5678")
    await client.set_enabled(subject, False)
    assert await client.find_user("zarya.known") == "user-9"
    assert await client.find_user("zarya.unknown") is None
    assert await client.create_organization("sever", "Север") == "org-1"
    token_calls = [c for c in double.calls if c[1].endswith("/token")]
    assert len(token_calls) == 1  # токен кэшируется до истечения
    assert ("POST", "/admin/realms/shifts/organizations/org-1/members") in double.calls


async def test_conflict_and_upstream_errors(kc):
    double, client = kc
    double.user_status = 409
    with pytest.raises(AlreadyExistsError):
        await client.create_user("zarya.dup", "x")
    double.user_status = 500
    with pytest.raises(UpstreamUnavailableError):
        await client.create_user("zarya.err", "x")
    double.user_status = 201
    double.location = False
    with pytest.raises(UpstreamUnavailableError, match="user id"):
        await client.create_user("zarya.noloc", "x")
    with pytest.raises(UpstreamUnavailableError, match="organization id"):
        await client.create_organization("x", "X")


async def test_bad_request_becomes_domain_validation(kc):
    double, client = kc
    double.user_status = 400
    with pytest.raises(DomainValidationError, match="keycloak отклонил") as info:
        await client.create_user("zarya.weak", "x")
    assert info.value.details == {"reason": "Password policy not met"}
    double.user_error_json = False  # тело не JSON — берём текст ответа
    with pytest.raises(DomainValidationError) as info:
        await client.create_user("zarya.weak", "x")
    assert info.value.details == {"reason": "Bad Request"}


async def test_token_endpoint_failure_and_transport_error():
    double = KeycloakDouble()
    double.token_status = 503
    client = KeycloakAdminClient(
        http=httpx.AsyncClient(transport=httpx.MockTransport(double.handler)),
        base_url="https://kc.test",
        realm="r",
        client_id="c",
        client_secret="s",
    )
    with pytest.raises(UpstreamUnavailableError, match="token"):
        await client.find_user("x")

    def broken(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    dead = KeycloakAdminClient(
        http=httpx.AsyncClient(transport=httpx.MockTransport(broken)),
        base_url="https://kc.test",
        realm="r",
        client_id="c",
        client_secret="s",
    )
    with pytest.raises(UpstreamUnavailableError):
        await dead.find_user("x")
    double_ok = KeycloakDouble()
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 300})
        calls["n"] += 1
        raise httpx.ReadTimeout("slow")

    flaky_client = KeycloakAdminClient(
        http=httpx.AsyncClient(transport=httpx.MockTransport(flaky)),
        base_url="https://kc.test",
        realm="r",
        client_id="c",
        client_secret="s",
    )
    with pytest.raises(UpstreamUnavailableError, match="admin api"):
        await flaky_client.set_enabled("u", True)
    assert calls["n"] == 1 and double_ok is not None


async def test_fake_identity_rejects_duplicates():
    fake = FakeIdentityAdmin()
    subject = await fake.create_user("a.b", "p")
    with pytest.raises(AlreadyExistsError):
        await fake.create_user("a.b", "p")
    await fake.add_member("org", subject)
    assert await fake.list_members("org") == {subject}
    assert json.dumps(fake.members, default=list)
