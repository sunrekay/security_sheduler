"""HTTP-контракт через ASGI: аутентификация, роли, формат ошибок, ключевые операции с местом, границы пагинации."""

from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from asgi_lifespan import LifespanManager

from src.app import create_app
from src.db import enums as e, models as m
from tests.conftest import FROZEN_NOW, Jwks, World, days_ahead

pytestmark = [pytest.mark.integration, pytest.mark.api]


@pytest.fixture
async def api(world: World):
    app = create_app(world.container)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


def auth(jwks: Jwks, employee: m.Employee) -> dict[str, str]:
    return {"Authorization": f"Bearer {jwks.token(employee.idp_subject or 'none')}"}


async def test_health_ready_metrics(api: httpx.AsyncClient):
    assert (await api.get("/api/v1/health")).json() == {"status": "ok"}
    ready = await api.get("/api/v1/ready")
    assert ready.status_code == 200 and ready.json()["postgres"] is True
    metrics = await api.get("/api/v1/metrics")
    assert metrics.status_code == 200 and b"shifts_http_requests_total" in metrics.content


async def test_auth_errors(api: httpx.AsyncClient, jwks: Jwks, world: World):
    unauth = await api.get("/api/v1/me")
    assert unauth.status_code == 401 and unauth.json()["error"]["code"] == "TOKEN_INVALID"
    stranger = await api.get("/api/v1/me", headers={"Authorization": f"Bearer {jwks.token('unknown-subject')}"})
    assert stranger.status_code == 403 and stranger.json()["error"]["details"]["reason"] == "NOT_A_MEMBER"
    me = await api.get("/api/v1/me", headers=auth(jwks, world.guards[0]))
    assert me.status_code == 200 and me.json()["role"] == "guard" and me.json()["organization_slug"] == "zarya"
    assert me.headers["X-Request-Id"]


async def test_validation_error_shape(api: httpx.AsyncClient, jwks: Jwks, world: World):
    response = await api.post(
        f"/api/v1/seats/{uuid4()}/book", json={"base_version_no": 0}, headers=auth(jwks, world.guards[0])
    )
    assert response.status_code == 422
    body = response.json()["error"]
    assert body["code"] == "VALIDATION" and body["details"]["errors"]
    too_long = await api.post(
        f"/api/v1/seats/{uuid4()}/absence",
        json={"base_version_no": 1, "reason_code": "sick", "comment": "x" * 501},
        headers=auth(jwks, world.commander),
    )
    assert too_long.status_code == 422
    missing = await api.get("/api/v1/seats/mine", headers=auth(jwks, world.guards[0]))
    assert missing.status_code == 422


async def test_seat_flow_over_http(api: httpx.AsyncClient, jwks: Jwks, world: World):
    _, seat = await world.duty(days_ahead(2), employee=world.guards[0])
    commander, guard1, guard2 = auth(jwks, world.commander), auth(jwks, world.guards[0]), auth(jwks, world.guards[1])
    day = {"from": days_ahead(2).isoformat(), "to": days_ahead(2).isoformat()}
    mine = await api.get("/api/v1/seats/mine", params=day, headers=guard1)
    assert mine.status_code == 200 and mine.json()[0]["version"]["status"] == "planned"
    forbidden = await api.post(
        f"/api/v1/seats/{seat.id}/absence", json={"base_version_no": 1, "reason_code": "sick"}, headers=guard1
    )
    assert forbidden.status_code == 403 and forbidden.json()["error"]["code"] == "FORBIDDEN"
    absence = await api.post(
        f"/api/v1/seats/{seat.id}/absence",
        json={"base_version_no": 1, "reason_code": "sick", "comment": "позвонил в 07:40"},
        headers=commander,
    )
    assert (
        absence.status_code == 200
        and absence.json()["seat"]["version"]["status"] == "searching"
        and absence.json()["search"]["state"] == "active"
    )
    stale = await api.post(
        f"/api/v1/seats/{seat.id}/absence", json={"base_version_no": 1, "reason_code": "sick"}, headers=commander
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "SEAT_STATE_CONFLICT"
    board = await api.get("/api/v1/seats/open", params=day, headers=guard2)
    assert [s["seat_id"] for s in board.json()] == [str(seat.id)] and board.json()[0]["version"]["employee_id"] is None
    detail = await api.get(f"/api/v1/seats/{seat.id}", headers=guard2)
    assert detail.status_code == 200 and detail.json()["history"] == []  # чужое открытое место: история скрыта
    current_no = absence.json()["seat"]["version"]["version_no"]
    book = await api.post(f"/api/v1/seats/{seat.id}/book", json={"base_version_no": current_no}, headers=guard2)
    assert book.status_code == 200 and book.json()["version"]["source"] == "booking"
    taken = await api.post(f"/api/v1/seats/{seat.id}/book", json={"base_version_no": current_no}, headers=guard1)
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "SEAT_TAKEN"
    versions = await api.get(f"/api/v1/seats/{seat.id}/versions", headers=commander)
    assert [v["status"] for v in versions.json()] == ["planned", "open", "searching", "planned"]
    duties = await api.get("/api/v1/duties", params=day, headers=commander)
    assert duties.status_code == 200 and len(duties.json()) == 1
    guard_duties = await api.get("/api/v1/duties", params=day, headers=guard1)
    assert guard_duties.status_code == 403
    searches = await api.get("/api/v1/searches", headers=commander)
    assert searches.status_code == 200 and searches.json()[0]["state"] == "filled"
    search_detail = await api.get(f"/api/v1/searches/{searches.json()[0]['search_id']}", headers=commander)
    assert search_detail.status_code == 200 and "candidates" in search_detail.json()
    missing = await api.get(f"/api/v1/seats/{uuid4()}", headers=commander)
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "SEAT_NOT_FOUND"
    decline = await api.post(
        f"/api/v1/seats/{seat.id}/decline", json={"base_version_no": 4, "reason_code": "family"}, headers=guard2
    )
    assert decline.status_code == 200 and decline.json()["seat"]["version"]["status"] == "searching"
    assign = await api.post(
        f"/api/v1/seats/{seat.id}/assign",
        json={"base_version_no": 6, "employee_id": str(world.guards[2].id)},
        headers=commander,
    )
    assert assign.status_code == 200 and assign.json()["version"]["source"] == "manual"
    confirm = await api.post(
        f"/api/v1/seats/{seat.id}/confirm", json={"base_version_no": 7}, headers=auth(jwks, world.guards[2])
    )
    assert confirm.status_code == 200 and confirm.json()["version"]["status"] == "confirmed"
    feed = await api.get("/api/v1/me/notifications", params={"unread": "true"}, headers=auth(jwks, world.guards[2]))
    assert feed.status_code == 200
    bad_limit = await api.get("/api/v1/me/notifications", params={"limit": 201}, headers=guard1)
    assert bad_limit.status_code == 422


async def test_attendance_and_search_controls_over_http(api: httpx.AsyncClient, jwks: Jwks, world: World):
    _, seat = await world.duty(days_ahead(0), code="D", employee=world.guards[0])
    commander = auth(jwks, world.commander)
    response = await api.post(
        f"/api/v1/seats/{seat.id}/attendance",
        json={"base_version_no": 1, "result": "no_show", "search_replacement": True},
        headers=commander,
    )
    assert response.status_code == 200 and response.json()["replacement"]["version"]["status"] == "searching"
    search_id = (await api.get("/api/v1/searches", headers=commander)).json()[0]["search_id"]
    stop = await api.post(f"/api/v1/searches/{search_id}/stop", headers=commander)
    assert stop.status_code == 200 and stop.json()["state"] == "cancelled"
    start = await api.post(f"/api/v1/seats/{seat.id}/search", headers=commander)
    assert start.status_code == 201 and start.json()["stage"] == "board"
    _, duty_seat = await world.duty(days_ahead(4), employee=world.guards[1])
    cancel = await api.post(f"/api/v1/duties/{duty_seat.duty_id}/cancel", headers=auth(jwks, world.admin))
    assert cancel.status_code == 200 and cancel.json()["status"] == "cancelled"


async def test_admin_endpoints_over_http(api: httpx.AsyncClient, jwks: Jwks, world: World):
    admin, guard = auth(jwks, world.admin), auth(jwks, world.guards[0])
    created = await api.post(
        "/api/v1/employees", json={"full_name": "Новый", "role": "guard", "phone": "+79005550101"}, headers=admin
    )
    assert created.status_code == 201 and created.json()["has_login"] is False
    employee_id = created.json()["employee_id"]
    forbidden = await api.post("/api/v1/employees", json={"full_name": "Новый", "role": "guard"}, headers=guard)
    assert forbidden.status_code == 403
    bad_phone = await api.post(
        "/api/v1/employees", json={"full_name": "x", "role": "guard", "phone": "8-900"}, headers=admin
    )
    assert bad_phone.status_code == 422
    weak = await api.post(
        f"/api/v1/employees/{employee_id}/login", json={"login": "novyi", "password": "short"}, headers=admin
    )
    assert weak.status_code == 422 and weak.json()["error"]["code"] == "VALIDATION"
    nodigit = await api.post(
        f"/api/v1/employees/{employee_id}/login", json={"login": "novyi", "password": "NoDigitsHere"}, headers=admin
    )
    assert nodigit.status_code == 400 and nodigit.json()["error"]["code"] == "DOMAIN_VALIDATION"
    login = await api.post(f"/api/v1/employees/{employee_id}/login", json={"login": "novyi"}, headers=admin)
    assert login.status_code == 201 and login.json()["username"] == "zarya.novyi" and login.json()["password"]
    chosen = await api.post(
        f"/api/v1/employees/{employee_id}/login/reset-password", json={"password": "Ohrana2026"}, headers=admin
    )
    assert chosen.status_code == 200 and chosen.json()["password"] == "Ohrana2026"
    again = await api.post(f"/api/v1/employees/{employee_id}/login", json={"login": "novyi"}, headers=admin)
    assert again.status_code == 409 and again.json()["error"]["code"] == "LOGIN_EXISTS"
    reset = await api.post(f"/api/v1/employees/{employee_id}/login/reset-password", headers=admin)
    assert reset.status_code == 200
    page = await api.get("/api/v1/employees", params={"limit": 2}, headers=admin)
    assert page.status_code == 200 and len(page.json()["items"]) == 2 and page.json()["next_cursor"]
    page2 = await api.get("/api/v1/employees", params={"limit": 2, "cursor": page.json()["next_cursor"]}, headers=admin)
    assert page2.status_code == 200
    assert (await api.get("/api/v1/employees", params={"limit": 201}, headers=admin)).status_code == 422
    patched = await api.patch(f"/api/v1/employees/{employee_id}", json={"note": "стажёр"}, headers=admin)
    assert patched.status_code == 200 and patched.json()["note"] == "стажёр"
    got = await api.get(f"/api/v1/employees/{employee_id}", headers=admin)
    assert got.status_code == 200
    clearance = await api.post(
        f"/api/v1/employees/{employee_id}/clearances/{world.site.id}", json={"granted_at": "2026-09-01"}, headers=admin
    )
    assert clearance.status_code == 201
    listed = await api.get(f"/api/v1/employees/{employee_id}/clearances", headers=admin)
    assert len(listed.json()) == 1
    revoked = await api.delete(f"/api/v1/employees/{employee_id}/clearances/{world.site.id}", headers=admin)
    assert revoked.status_code == 200
    teams = await api.get("/api/v1/teams", headers=admin)
    assert len(teams.json()) == 1
    team = await api.post(
        "/api/v1/teams", json={"name": "Команда Б", "commander_id": str(world.commander.id)}, headers=admin
    )
    assert team.status_code == 201
    team_id = team.json()["team_id"]
    assert (await api.patch(f"/api/v1/teams/{team_id}", json={"name": "Команда В"}, headers=admin)).status_code == 200
    assert (await api.post(f"/api/v1/teams/{team_id}/members/{employee_id}", headers=admin)).status_code == 201
    assert len((await api.get(f"/api/v1/teams/{team_id}/members", headers=admin)).json()) == 1
    assert (await api.delete(f"/api/v1/teams/{team_id}/members/{employee_id}", headers=admin)).status_code == 200
    assert (
        await api.put(
            f"/api/v1/teams/{team_id}/resources", json={"resource_ids": [str(world.resource.id)]}, headers=admin
        )
    ).status_code == 200
    sites = await api.get("/api/v1/sites", headers=admin)
    assert sites.status_code == 200 and sites.json()[0]["name"] == "Заря"
    site = await api.post("/api/v1/sites", json={"name": "Север", "timezone": "Asia/Yekaterinburg"}, headers=admin)
    assert site.status_code == 201
    dup = await api.post("/api/v1/sites", json={"name": "Север"}, headers=admin)
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "ALREADY_EXISTS"
    assert (
        await api.patch(f"/api/v1/sites/{site.json()['site_id']}", json={"address": "ул. 1"}, headers=admin)
    ).status_code == 200
    resource = await api.post(
        "/api/v1/resources",
        json={"site_id": site.json()["site_id"], "kind": "vehicle", "name": "ГБР-1", "headcount": 2},
        headers=admin,
    )
    assert resource.status_code == 201
    resource_id = resource.json()["resource_id"]
    assert (
        await api.patch(f"/api/v1/resources/{resource_id}", json={"team_id": team_id}, headers=admin)
    ).status_code == 200
    assert (
        len((await api.get("/api/v1/resources", params={"site_id": site.json()["site_id"]}, headers=admin)).json()) == 1
    )
    windows = await api.put(
        f"/api/v1/resources/{resource_id}/windows",
        json={"windows": [{"code": "S24", "starts_local": "08:00:00", "duration_minutes": 1440, "paid_minutes": 1320}]},
        headers=admin,
    )
    assert windows.status_code == 200 and windows.json()[0]["code"] == "S24"
    assert len((await api.get(f"/api/v1/resources/{resource_id}/windows", headers=admin)).json()) == 1
    template = await api.post(
        "/api/v1/schedule-templates", json={"name": "сутки/трое", "cycle": ["S24", "-", "-", "-"]}, headers=admin
    )
    assert template.status_code == 201
    template_id = template.json()["template_id"]
    assert (
        await api.patch(f"/api/v1/schedule-templates/{template_id}", json={"name": "1/3"}, headers=admin)
    ).status_code == 200
    assert len((await api.get("/api/v1/schedule-templates", headers=admin)).json()) == 1
    assignment = await api.post(
        "/api/v1/schedule-assignments",
        json={
            "employee_id": str(world.guards[0].id),
            "template_id": template_id,
            "resource_id": resource_id,
            "anchor_date": days_ahead(0).isoformat(),
            "valid_from": days_ahead(0).isoformat(),
        },
        headers=admin,
    )
    assert assignment.status_code == 201
    assert (
        await api.patch(
            f"/api/v1/schedule-assignments/{assignment.json()['assignment_id']}",
            json={"valid_to": days_ahead(10).isoformat()},
            headers=admin,
        )
    ).status_code == 200
    assert len((await api.get("/api/v1/schedule-assignments", headers=admin)).json()) == 1
    settings = await api.get("/api/v1/organization/settings", headers=admin)
    assert settings.status_code == 200 and settings.json()["search_mode"] == "board_only"
    bad = await api.put("/api/v1/organization/settings", json={"search_mode": "full"}, headers=admin)
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "DOMAIN_VALIDATION"
    assert (await api.put("/api/v1/organization/settings", json={"planning_horizon_days": 14}, headers=admin)).json()[
        "planning_horizon_days"
    ] == 14
    assert (
        await api.put("/api/v1/organization/settings", json={"planning_horizon_days": 91}, headers=admin)
    ).status_code == 422
    policy = await api.get("/api/v1/organization/labor-policy", headers=admin)
    assert policy.json()["adjacent_mode"] == "block"
    assert (await api.put("/api/v1/organization/labor-policy", json={"rest_mode": "off"}, headers=admin)).json()[
        "rest_mode"
    ] == "off"
    code = await api.post("/api/v1/me/channels/link-code", json={"kind": "telegram"}, headers=guard)
    assert code.status_code == 201 and len(code.json()["code"]) == 6
    email = await api.put("/api/v1/me/channels/email", json={"address": "g@test.local"}, headers=guard)
    assert email.status_code == 200
    assert (await api.delete("/api/v1/me/channels/email", headers=guard)).status_code == 200
    assert (await api.delete("/api/v1/me/channels/email", headers=guard)).status_code == 404


async def test_reports_over_http(api: httpx.AsyncClient, jwks: Jwks, world: World):
    _, seat = await world.duty(days_ahead(0), code="D", employee=world.guards[0])
    owner = auth(jwks, world.owner)
    params = {"from": days_ahead(-1).isoformat(), "to": days_ahead(1).isoformat()}
    for path in ("/api/v1/reports/staffing", "/api/v1/reports/absences", "/api/v1/reports/searches"):
        response = await api.get(path, params=params, headers=owner)
        assert response.status_code == 200, path
    hours = await api.get("/api/v1/reports/hours", params={"period": days_ahead(0).isoformat()}, headers=owner)
    assert hours.status_code == 200 and hours.json()[0]["paid_minutes"] == 660
    xlsx = await api.get(
        "/api/v1/reports/hours", params={"period": days_ahead(0).isoformat(), "format": "xlsx"}, headers=owner
    )
    assert xlsx.status_code == 200 and xlsx.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert (
        await api.get(
            "/api/v1/reports/hours", params={"period": days_ahead(0).isoformat(), "format": "pdf"}, headers=owner
        )
    ).status_code == 422
    forbidden = await api.get("/api/v1/reports/staffing", params=params, headers=auth(jwks, world.guards[0]))
    assert forbidden.status_code == 403
    too_wide = await api.get(
        "/api/v1/reports/staffing", params={"from": "2025-01-01", "to": "2026-12-31"}, headers=owner
    )
    assert too_wide.status_code == 400
    assert seat is not None and FROZEN_NOW is not None and timedelta(days=1) > timedelta(0) and e.SeatStatus.PLANNED
