from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import Page, expect


def cabinet(page: Page, *roles: str) -> str:
    role = urlsplit(page.url).path.split("/")[1]
    if role not in roles:
        pytest.skip("Для проверки нужен кабинет " + " или ".join(roles))
    return role


def test_settings_match_organization(logged_in: Page, base_url: str) -> None:
    page = logged_in
    role = cabinet(page, "admin", "owner")
    with (
        page.expect_response(f"{base_url}/api/v1/organization/settings") as settings,
        page.expect_response(f"{base_url}/api/v1/organization/labor-policy") as policy,
    ):
        page.goto(f"{base_url}/{role}/settings")
    assert settings.value.ok and policy.value.ok
    current, rules = settings.value.json(), policy.value.json()
    expect(page.get_by_label("Горизонт планирования")).to_have_value(
        str(current["planning_horizon_days"])
    )
    expect(page.get_by_label("Открывать поиск за")).to_have_value(
        str(current["search_horizon_hours"])
    )
    expect(page.get_by_label("Смежные смены")).to_have_value(rules["adjacent_mode"])
    assert (
        round(float(page.get_by_label("Минимум отдыха").input_value()) * 60)
        == rules["min_rest_minutes"]
    )
    save = page.get_by_role("button", name="Сохранить", exact=True)
    expect(save).to_have_count(2)
    expect(save.first).to_be_disabled()
    expect(save.last).to_be_disabled()


def test_schedule_matches_assignments(logged_in: Page, base_url: str) -> None:
    page = logged_in
    cabinet(page, "admin")
    with (
        page.expect_response(f"{base_url}/api/v1/schedule-templates") as templates,
        page.expect_response(f"{base_url}/api/v1/schedule-assignments") as assignments,
    ):
        page.goto(f"{base_url}/admin/schedule")
    assert templates.value.ok and assignments.value.ok
    expect(page.get_by_role("heading", name="Назначения")).to_be_visible()
    expect(page.locator("main tbody tr")).to_have_count(len(assignments.value.json()))
    expect(page.get_by_role("combobox", name="Шаблон").locator("option")).to_have_count(
        len(templates.value.json()) + 1
    )


def test_team_selection_matches_resources(logged_in: Page, base_url: str) -> None:
    page = logged_in
    cabinet(page, "admin")
    with (
        page.expect_response(f"{base_url}/api/v1/teams") as teams,
        page.expect_response(f"{base_url}/api/v1/resources") as resources,
    ):
        page.goto(f"{base_url}/admin/teams")
    assert teams.value.ok and resources.value.ok
    rows = resources.value.json()
    if not rows:
        expect(page.get_by_label("Ресурсы команды")).to_have_count(0)
        return
    for i, team in enumerate(teams.value.json()):
        assigned = [
            row["resource_id"] for row in rows if row["team_id"] == team["team_id"]
        ]
        expect(page.get_by_label("Ресурсы команды").nth(i)).to_have_values(assigned)
        expect(
            page.get_by_role("button", name="Закрепить ресурсы").nth(i)
        ).to_be_disabled()


def test_owner_report_ranges_include_both_dates(logged_in: Page, base_url: str) -> None:
    page = logged_in
    cabinet(page, "owner")
    reports = f"{base_url}/api/v1/reports"
    with (
        page.expect_response(f"{reports}/staffing?*") as week,
        page.expect_response(f"{reports}/absences?*") as absences,
        page.expect_response(f"{reports}/searches?*") as searches,
    ):
        page.goto(f"{base_url}/owner")
    with page.expect_response(f"{reports}/staffing?*") as summary:
        page.goto(f"{base_url}/owner/reports")
    for result, days in ((week, 7), (absences, 14), (searches, 14), (summary, 14)):
        assert result.value.ok
        params = parse_qs(urlsplit(result.value.url).query)
        start = date.fromisoformat(params["from"][0])
        end = date.fromisoformat(params["to"][0])
        assert (end - start).days + 1 == days
