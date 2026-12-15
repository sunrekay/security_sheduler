"""Матрица правил × режимов × сценариев, границы порогов (I6)."""

from datetime import UTC, datetime, timedelta

import pytest

from src.db import enums as e
from src.services.labor_rules import CandidateContext, RulePolicy, Window, evaluate_filters, evaluate_rules

pytestmark = pytest.mark.unit

DUTY = Window(datetime(2026, 9, 10, 5, 0, tzinfo=UTC), datetime(2026, 9, 10, 17, 0, tzinfo=UTC))
WEEK = (datetime(2026, 9, 6, 21, 0, tzinfo=UTC), datetime(2026, 9, 13, 21, 0, tzinfo=UTC))


def ctx(**kwargs):
    base = {
        "status": e.EmployeeStatus.ACTIVE,
        "is_schedulable": True,
        "has_clearance": True,
        "is_previous_occupant": False,
        "reachable": True,
        "week_start": WEEK[0],
        "week_end": WEEK[1],
    }
    base.update(kwargs)
    return CandidateContext(**base)


def test_clean_candidate_is_eligible():
    result = evaluate_rules(RulePolicy(), ctx(), DUTY, automatic=True)
    assert result.eligible and result.warnings == () and result.rest_before_minutes is None


@pytest.mark.parametrize(
    ("override", "code"),
    [
        ({"status": e.EmployeeStatus.ON_LEAVE}, "F_STATUS"),
        ({"is_schedulable": False}, "F_STATUS"),
        ({"has_clearance": False}, "F_CLEARANCE"),
        ({"is_previous_occupant": True}, "F_OVERLAP"),
        (
            {"neighbors": (Window(DUTY.starts_at - timedelta(hours=1), DUTY.starts_at + timedelta(hours=1)),)},
            "F_OVERLAP",
        ),
    ],
)
def test_filters(override, code):
    assert code in evaluate_filters(ctx(**override), DUTY, automatic=True)


def test_unreachable_only_for_automatic():
    assert evaluate_filters(ctx(reachable=False), DUTY, automatic=True) == ("F_UNREACHABLE",)
    assert evaluate_filters(ctx(reachable=False), DUTY, automatic=False) == ()


@pytest.mark.parametrize("mode", list(e.RuleMode))
@pytest.mark.parametrize(
    ("rule", "context", "policy_kwargs"),
    [
        ("R_ADJACENT", {"neighbors": (Window(DUTY.starts_at - timedelta(hours=12), DUTY.starts_at),)}, {}),
        ("R_REST", {"neighbors": (Window(DUTY.ends_at + timedelta(hours=6), DUTY.ends_at + timedelta(hours=18)),)}, {}),
        (
            "R_WEEKLY_REST",
            {
                "neighbors": (
                    Window(WEEK[0] + timedelta(hours=30), WEEK[0] + timedelta(hours=42)),
                    Window(WEEK[1] - timedelta(hours=40), WEEK[1] - timedelta(hours=28)),
                )
            },
            {},
        ),
        ("R_PERIOD_NORM", {"period_paid_minutes": 9000, "period_norm_minutes": 9600}, {}),
        ("R_OVERTIME_CAP", {"year_paid_minutes": 120000, "year_norm_minutes": 118000}, {"overtime_cap_minutes": 1000}),
    ],
)
def test_rule_modes_matrix(rule, context, policy_kwargs, mode):
    field = {
        "R_ADJACENT": "adjacent_mode",
        "R_REST": "rest_mode",
        "R_WEEKLY_REST": "weekly_rest_mode",
        "R_PERIOD_NORM": "period_norm_mode",
        "R_OVERTIME_CAP": "overtime_cap_mode",
    }[rule]
    policy = RulePolicy(**{field: mode, **policy_kwargs})
    result = evaluate_rules(policy, ctx(**context), DUTY, automatic=False)
    if mode is e.RuleMode.BLOCK:
        assert rule in result.blocked_by and not result.eligible
    elif mode is e.RuleMode.WARN:
        assert rule in result.warnings and result.eligible
    else:
        assert rule not in result.blocked_by + result.warnings


@pytest.mark.parametrize(("gap_hours", "violates"), [(12, False), (11, True)])
def test_rest_boundary(gap_hours, violates):
    neighbor = Window(DUTY.starts_at - timedelta(hours=gap_hours + 12), DUTY.starts_at - timedelta(hours=gap_hours))
    result = evaluate_rules(RulePolicy(rest_mode=e.RuleMode.BLOCK), ctx(neighbors=(neighbor,)), DUTY, automatic=False)
    assert ("R_REST" in result.blocked_by) is violates
    assert result.rest_before_minutes == gap_hours * 60


def test_weekly_rest_boundary_exact_threshold_passes():
    # свободный промежуток ровно 42 часа между двумя сменами
    first = Window(WEEK[0], WEEK[0] + timedelta(hours=12))
    second_start = first.ends_at + timedelta(hours=42)
    duty = Window(second_start, second_start + timedelta(hours=12))
    tight = ctx(neighbors=(first, Window(duty.ends_at + timedelta(hours=1), WEEK[1])))
    result = evaluate_rules(RulePolicy(weekly_rest_mode=e.RuleMode.BLOCK), tight, duty, automatic=False)
    assert "R_WEEKLY_REST" not in result.blocked_by
    tighter = ctx(
        neighbors=(
            Window(first.starts_at, first.ends_at + timedelta(minutes=1)),
            Window(duty.ends_at + timedelta(hours=1), WEEK[1]),
        )
    )
    assert (
        "R_WEEKLY_REST"
        in evaluate_rules(RulePolicy(weekly_rest_mode=e.RuleMode.BLOCK), tighter, duty, automatic=False).blocked_by
    )


def test_period_norm_boundary():
    exact = ctx(period_paid_minutes=8880, period_norm_minutes=9600)  # 8880 + 720 = 9600 — не превышение
    assert "R_PERIOD_NORM" not in evaluate_rules(RulePolicy(), exact, DUTY, automatic=False).warnings
    over = ctx(period_paid_minutes=8881, period_norm_minutes=9600)
    assert "R_PERIOD_NORM" in evaluate_rules(RulePolicy(), over, DUTY, automatic=False).warnings


def test_policy_from_model_roundtrip():
    class Model:
        adjacent_mode = e.RuleMode.OFF
        adjacent_gap_minutes = 30
        rest_mode = e.RuleMode.BLOCK
        min_rest_minutes = 600
        weekly_rest_mode = e.RuleMode.OFF
        weekly_rest_minutes = 2000
        period_norm_mode = e.RuleMode.OFF
        overtime_cap_mode = e.RuleMode.BLOCK
        overtime_cap_minutes = 100

    policy = RulePolicy.from_model(Model())  # type: ignore[arg-type]
    assert policy.rest_mode is e.RuleMode.BLOCK and policy.adjacent_gap_minutes == 30


def test_norm_uses_paid_minutes_but_rest_uses_full_window():
    shift = Window(DUTY.starts_at, DUTY.ends_at, paid_minutes=660)
    neighbor = Window(DUTY.ends_at, DUTY.ends_at + timedelta(hours=12))
    context = ctx(period_paid_minutes=9000, period_norm_minutes=9660, neighbors=(neighbor,))
    result = evaluate_rules(RulePolicy(), context, shift, automatic=False)
    assert "R_PERIOD_NORM" not in result.warnings and "R_ADJACENT" in result.blocked_by
