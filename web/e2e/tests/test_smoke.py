"""Проверяем поведение и структуру, не тексты данных: вход, навигация по роли, доска и лента отвечают."""

import re

from playwright.sync_api import Page, expect


CABINETS = ("/owner", "/admin", "/commander", "/guard")


def test_anonymous_is_sent_straight_to_keycloak(page: Page, base_url: str) -> None:
    page.goto(base_url)
    expect(page).to_have_url(re.compile(r"/realms/shifts/protocol/openid-connect/auth"))
    expect(page.get_by_role("button", name=re.compile("Sign In|Вход"))).to_be_visible()


def test_login_lands_in_role_cabinet(logged_in: Page) -> None:
    expect(logged_in).to_have_url(re.compile("|".join(re.escape(c) for c in CABINETS)))
    nav = logged_in.get_by_role("navigation")  # одна оболочка: нижняя панель, колокольчик и аватар в шапке
    expect(nav).to_be_visible()
    expect(logged_in.get_by_role("link", name="События")).to_be_visible()
    expect(logged_in.get_by_role("link", name="Профиль").first).to_be_visible()


def test_foreign_cabinet_redirects_to_own(logged_in: Page, base_url: str) -> None:
    own = next(c for c in CABINETS if c in logged_in.url)
    other = next(c for c in CABINETS if c != own)
    logged_in.goto(f"{base_url}{other}/feed")
    expect(logged_in).to_have_url(re.compile(re.escape(own)))


def test_feed_and_replacements_render_without_errors(logged_in: Page, base_url: str) -> None:
    errors: list[str] = []
    logged_in.on("pageerror", lambda exc: errors.append(str(exc)))
    logged_in.get_by_role("link", name="События").click()
    expect(logged_in.get_by_role("heading", level=1)).to_have_text("События")
    if logged_in.get_by_role("link", name="Замены").count():  # только у сотрудника в графике (ADR 0014)
        logged_in.get_by_role("link", name="Замены").click()
        expect(logged_in.get_by_role("heading", level=1)).to_have_text("Замены")
        logged_in.get_by_role("tab", name=re.compile("^Все")).click()
        expect(logged_in.get_by_role("tab", name=re.compile("^Все"))).to_have_attribute("aria-selected", "true")
    assert errors == []


def test_api_requests_carry_bearer_and_request_id(logged_in: Page, base_url: str) -> None:
    with logged_in.expect_response(re.compile(r"/api/v1/me/notifications")) as response_info:
        logged_in.get_by_role("link", name="События").click()
    response = response_info.value
    assert response.status == 200
    assert response.request.headers.get("authorization", "").startswith("Bearer ")
    assert response.headers.get("x-request-id")


def test_logout_returns_to_keycloak_form(logged_in: Page) -> None:
    logged_in.get_by_role("link", name="Профиль").first.click()
    logged_in.get_by_role("button", name="Выйти").click()
    expect(logged_in).to_have_url(re.compile(r"/realms/shifts/protocol/openid-connect/auth"))
