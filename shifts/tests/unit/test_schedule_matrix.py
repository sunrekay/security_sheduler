"""Математика шаблонов, окон, недели и тихих часов; матрица каналов; шаблоны текстов."""

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from src.db import enums as e
from src.exceptions import DomainValidationError
from src.services import schedule
from src.services.notification_matrix import ALLOWED, Recipient, is_reachable, select_channels
from src.services.seat_engine import ALLOWED_TRANSITIONS, check_transition, period_months, period_start_for
from src.services.templates import render, validate_params

pytestmark = pytest.mark.unit
MSK = ZoneInfo("Europe/Moscow")


def test_token_cycle_and_validation():
    cycle = ["D", "N", "-", "-"]
    anchor = date(2026, 9, 1)
    assert [schedule.token_for(cycle, anchor, date(2026, 9, d)) for d in range(1, 6)] == ["D", "N", "-", "-", "D"]
    schedule.validate_cycle(cycle, {"D", "N"})
    with pytest.raises(DomainValidationError, match="длина"):
        schedule.validate_cycle(["D"])
    with pytest.raises(DomainValidationError, match="длина"):
        schedule.validate_cycle(["D"] * 32)
    with pytest.raises(DomainValidationError, match="рабочих"):
        schedule.validate_cycle(["-", "-"])
    with pytest.raises(DomainValidationError, match="без окна"):
        schedule.validate_cycle(["D", "X"], {"D"})


def test_window_bounds_night_crosses_midnight():
    starts, ends = schedule.window_bounds(date(2026, 9, 10), time(20, 0), 720, MSK)
    assert starts == datetime(2026, 9, 10, 17, 0, tzinfo=UTC)
    assert ends == datetime(2026, 9, 11, 5, 0, tzinfo=UTC)
    assert schedule.local_date(ends, MSK) == date(2026, 9, 11)


def test_week_bounds_monday_in_org_timezone():
    start, end = schedule.week_bounds(datetime(2026, 9, 9, 12, 0, tzinfo=UTC), MSK)  # среда
    assert start == datetime(2026, 9, 6, 21, 0, tzinfo=UTC)  # пн 00:00 МСК
    assert end - start == datetime(2026, 9, 14) - datetime(2026, 9, 7)


@pytest.mark.parametrize(
    ("moment_local", "expected"),
    [((23, 0), True), ((6, 59), True), ((7, 0), False), ((21, 59), False), ((22, 0), True)],
)
def test_quiet_hours_cross_midnight(moment_local, expected):
    moment = datetime(2026, 9, 10, *moment_local, tzinfo=MSK)
    assert schedule.in_quiet_hours(moment, time(22, 0), time(7, 0), MSK) is expected
    assert schedule.in_quiet_hours(datetime(2026, 9, 10, 12, 0, tzinfo=MSK), time(10, 0), time(14, 0), MSK) is True


def test_night_minutes():
    starts, ends = schedule.window_bounds(date(2026, 9, 10), time(20, 0), 720, MSK)
    assert schedule.night_minutes(starts, ends, MSK) == 8 * 60
    day_s, day_e = schedule.window_bounds(date(2026, 9, 10), time(8, 0), 720, MSK)
    assert schedule.night_minutes(day_s, day_e, MSK) == 0


def test_zone_validation():
    with pytest.raises(DomainValidationError):
        schedule.zone("Mars/Olympus")


def test_period_helpers():
    assert period_start_for(date(2026, 8, 15), e.AccountingPeriod.QUARTER) == date(2026, 7, 1)
    assert period_start_for(date(2026, 8, 15), e.AccountingPeriod.YEAR) == date(2026, 1, 1)
    assert period_months(date(2026, 10, 1), e.AccountingPeriod.QUARTER) == [10, 11, 12]
    assert period_months(date(2026, 1, 1), e.AccountingPeriod.YEAR) == list(range(1, 13))


def test_transition_matrix_full():
    for current in e.SeatStatus:
        for target in e.SeatStatus:
            allowed = target in ALLOWED_TRANSITIONS[current]
            if allowed:
                check_transition(current, target)
            else:
                with pytest.raises(Exception, match="не допускается"):
                    check_transition(current, target)
    assert ALLOWED_TRANSITIONS[e.SeatStatus.NO_SHOW] == {e.SeatStatus.OPEN}
    assert not ALLOWED_TRANSITIONS[e.SeatStatus.COMPLETED]


ENABLED_V1 = frozenset({e.DeliveryChannel.INAPP, e.DeliveryChannel.EMAIL})
ENABLED_ALL = frozenset(e.DeliveryChannel)


def test_channel_matrix_employee_kinds_pick_one():
    rich = Recipient(has_login=True, messengers=(e.DeliveryChannel.TELEGRAM,), has_email=True, phone="+79001234567")
    assert select_channels(e.NotificationKind.CONFIRMATION, rich, ENABLED_V1) == [e.DeliveryChannel.INAPP]
    assert select_channels(e.NotificationKind.CONFIRMATION, rich, ENABLED_ALL) == [e.DeliveryChannel.TELEGRAM]
    phone_only = Recipient(has_login=False, phone="+79001234567")
    assert select_channels(e.NotificationKind.CONFIRMATION, phone_only, ENABLED_V1) == []
    assert select_channels(e.NotificationKind.CONFIRMATION, phone_only, ENABLED_ALL) == [e.DeliveryChannel.VOICE]
    assert select_channels(e.NotificationKind.OFFER, Recipient(has_login=True), ENABLED_ALL) == []


def test_channel_matrix_role_kinds_fan_out():
    admin = Recipient(has_login=True, messengers=(e.DeliveryChannel.MAX,), has_email=True)
    assert select_channels(e.NotificationKind.ESCALATION, admin, ENABLED_V1) == [
        e.DeliveryChannel.INAPP,
        e.DeliveryChannel.EMAIL,
    ]
    assert select_channels(e.NotificationKind.DIGEST, admin, ENABLED_ALL) == [
        e.DeliveryChannel.INAPP,
        e.DeliveryChannel.EMAIL,
    ]
    assert e.DeliveryChannel.EMAIL not in ALLOWED[e.NotificationKind.OFFER]
    assert is_reachable(Recipient(has_login=True), ENABLED_V1) and not is_reachable(
        Recipient(has_login=False), ENABLED_V1
    )
    assert not Recipient(has_login=False, phone="+7", voice_enabled=False).has_voice


def test_templates_render_and_params():
    subject, body = render(e.NotificationKind.CONFIRMATION, {"site_name": "Заря", "starts_local": "08:00"})
    assert "Заря" in subject and "{duration_hours}" in body
    assert validate_params({"site_name": "x"}) == {"site_name": "x"}
    with pytest.raises(ValueError, match="недопустимые"):
        validate_params({"phone": "+7"})
    for kind in e.NotificationKind:
        render(kind, {})
