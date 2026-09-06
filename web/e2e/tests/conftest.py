"""Живой стек: базовый URL и логин из окружения; ничего не мокается (testing.md §e2e)."""

import os

import pytest
from playwright.sync_api import Page, expect


@pytest.fixture(scope="session")
def base_url() -> str:
    return os.environ.get("E2E_BASE_URL", "http://localhost:5174").rstrip("/")


@pytest.fixture(scope="session")
def credentials() -> tuple[str, str]:
    username = os.environ.get("E2E_USERNAME")
    password = os.environ.get("E2E_PASSWORD")
    if not username or not password:
        pytest.skip("E2E_USERNAME / E2E_PASSWORD не заданы — стек с выданным логином недоступен")
    return username, password


@pytest.fixture
def logged_in(page: Page, base_url: str, credentials: tuple[str, str]) -> Page:
    """Вход через форму Keycloak (PKCE): редирект на realm → форма → обратно в кабинет роли."""
    username, password = credentials
    page.goto(base_url)  # без промежуточного экрана: приложение само уводит на форму Keycloak
    page.get_by_label("Username or email").or_(page.get_by_label("Имя пользователя")).fill(username)
    page.get_by_label("Password").or_(page.get_by_label("Пароль")).fill(password)
    page.get_by_role("button", name="Sign In").or_(page.get_by_role("button", name="Вход")).click()
    expect(page.get_by_role("navigation")).to_be_visible()
    return page
