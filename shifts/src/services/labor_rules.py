"""Правила ТК и фильтры кандидатов: чистые функции над простыми входами. Контракт — docs/shifts/labor-rules.md."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from src.db import enums as e
from src.db.models import LaborPolicy


@dataclass(frozen=True)
class Window:
    """Интервал занятости [starts_at, ends_at)."""

    starts_at: datetime
    ends_at: datetime
    paid_minutes: int | None = None


@dataclass(frozen=True)
class RulePolicy:
    """Снимок политики организации; значения по умолчанию совпадают с labor_policies."""

    adjacent_mode: e.RuleMode = e.RuleMode.BLOCK
    adjacent_gap_minutes: int = 0
    rest_mode: e.RuleMode = e.RuleMode.WARN
    min_rest_minutes: int = 720
    weekly_rest_mode: e.RuleMode = e.RuleMode.WARN
    weekly_rest_minutes: int = 2520
    period_norm_mode: e.RuleMode = e.RuleMode.WARN
    overtime_cap_mode: e.RuleMode = e.RuleMode.WARN
    overtime_cap_minutes: int = 7200

    @classmethod
    def from_model(cls, policy: LaborPolicy) -> RulePolicy:
        return cls(
            adjacent_mode=policy.adjacent_mode,
            adjacent_gap_minutes=policy.adjacent_gap_minutes,
            rest_mode=policy.rest_mode,
            min_rest_minutes=policy.min_rest_minutes,
            weekly_rest_mode=policy.weekly_rest_mode,
            weekly_rest_minutes=policy.weekly_rest_minutes,
            period_norm_mode=policy.period_norm_mode,
            overtime_cap_mode=policy.overtime_cap_mode,
            overtime_cap_minutes=policy.overtime_cap_minutes,
        )


@dataclass(frozen=True)
class CandidateContext:
    """Всё, что нужно правилам о сотруднике относительно одного наряда."""

    status: e.EmployeeStatus
    is_schedulable: bool
    has_clearance: bool
    is_previous_occupant: bool
    reachable: bool
    neighbors: tuple[Window, ...] = ()
    period_paid_minutes: int = 0
    period_norm_minutes: int = 0
    year_paid_minutes: int = 0
    year_norm_minutes: int = 0
    week_start: datetime | None = None
    week_end: datetime | None = None


@dataclass(frozen=True)
class Evaluation:
    """Результат проверки: коды фильтров, блокирующих правил и предупреждений."""

    excluded_by: tuple[str, ...] = ()
    blocked_by: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    rest_before_minutes: int | None = None
    rest_after_minutes: int | None = None
    details: dict[str, int] = field(default_factory=dict)

    @property
    def eligible(self) -> bool:
        return not self.excluded_by and not self.blocked_by


def _minutes(delta: timedelta) -> int:
    return int(delta.total_seconds() // 60)


def evaluate_filters(ctx: CandidateContext, duty: Window, *, automatic: bool) -> tuple[str, ...]:
    """Фильтры не настраиваются: F_UNREACHABLE только для автоматического поиска."""
    codes: list[str] = []
    if ctx.status is not e.EmployeeStatus.ACTIVE or not ctx.is_schedulable:
        codes.append(e.FilterCode.F_STATUS)
    if not ctx.has_clearance:
        codes.append(e.FilterCode.F_CLEARANCE)
    overlaps = any(n.starts_at < duty.ends_at and n.ends_at > duty.starts_at for n in ctx.neighbors)
    if overlaps or ctx.is_previous_occupant:
        codes.append(e.FilterCode.F_OVERLAP)
    if automatic and not ctx.reachable:
        codes.append(e.FilterCode.F_UNREACHABLE)
    return tuple(codes)


def _rests(ctx: CandidateContext, duty: Window) -> tuple[int | None, int | None]:
    before = [n for n in ctx.neighbors if n.ends_at <= duty.starts_at]
    after = [n for n in ctx.neighbors if n.starts_at >= duty.ends_at]
    rest_before = _minutes(duty.starts_at - max(n.ends_at for n in before)) if before else None
    rest_after = _minutes(min(n.starts_at for n in after) - duty.ends_at) if after else None
    return rest_before, rest_after


def _max_free_gap_minutes(ctx: CandidateContext, duty: Window) -> int | None:
    if ctx.week_start is None or ctx.week_end is None:
        return None
    busy = sorted(
        (max(w.starts_at, ctx.week_start), min(w.ends_at, ctx.week_end))
        for w in (*ctx.neighbors, duty)
        if w.ends_at > ctx.week_start and w.starts_at < ctx.week_end
    )
    cursor = ctx.week_start
    best = timedelta(0)
    for start, end in busy:
        if start > cursor:
            best = max(best, start - cursor)
        cursor = max(cursor, end)
    best = max(best, ctx.week_end - cursor)
    return _minutes(best)


def evaluate_rules(policy: RulePolicy, ctx: CandidateContext, duty: Window, *, automatic: bool) -> Evaluation:
    """Фильтры плюс правила ТК по режимам организации. block исключает, warn записывается, off не оценивается."""
    excluded = evaluate_filters(ctx, duty, automatic=automatic)
    rest_before, rest_after = _rests(ctx, duty)
    duty_minutes = duty.paid_minutes if duty.paid_minutes is not None else _minutes(duty.ends_at - duty.starts_at)
    violations: list[tuple[e.RuleCode, e.RuleMode]] = []
    gaps = [g for g in (rest_before, rest_after) if g is not None]
    if gaps and min(gaps) <= policy.adjacent_gap_minutes:
        violations.append((e.RuleCode.R_ADJACENT, policy.adjacent_mode))
    if gaps and min(gaps) < policy.min_rest_minutes:
        violations.append((e.RuleCode.R_REST, policy.rest_mode))
    free_gap = _max_free_gap_minutes(ctx, duty)
    if free_gap is not None and free_gap < policy.weekly_rest_minutes:
        violations.append((e.RuleCode.R_WEEKLY_REST, policy.weekly_rest_mode))
    if ctx.period_norm_minutes > 0 and ctx.period_paid_minutes + duty_minutes > ctx.period_norm_minutes:
        violations.append((e.RuleCode.R_PERIOD_NORM, policy.period_norm_mode))
    if ctx.year_norm_minutes > 0:
        overtime = ctx.year_paid_minutes + duty_minutes - ctx.year_norm_minutes
        if overtime > policy.overtime_cap_minutes:
            violations.append((e.RuleCode.R_OVERTIME_CAP, policy.overtime_cap_mode))
    blocked = tuple(code.value for code, mode in violations if mode is e.RuleMode.BLOCK)
    warnings = tuple(code.value for code, mode in violations if mode is e.RuleMode.WARN)
    return Evaluation(
        excluded_by=excluded,
        blocked_by=blocked,
        warnings=warnings,
        rest_before_minutes=rest_before,
        rest_after_minutes=rest_after,
        details={"free_gap_minutes": free_gap} if free_gap is not None else {},
    )
