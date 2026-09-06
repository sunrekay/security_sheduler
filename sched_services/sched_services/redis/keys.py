"""Билдеры ключей: префиксы фиксированы, части санитизируются. Руками ключи не клеим."""

from __future__ import annotations

import re

_SAFE = re.compile(r"[^A-Za-z0-9_.:@-]")
_MAX_PART = 100


def _part(value: object) -> str:
    text = _SAFE.sub("_", str(value))[:_MAX_PART]
    if not text:
        raise ValueError("пустая часть ключа Redis")
    return text


def rate_limit_key(kind: str, subject: str) -> str:
    return f"rl:{_part(kind)}:{_part(subject)}"


def lock_key(job: str, organization_id: object | None = None) -> str:
    base = f"lock:cron:{_part(job)}"
    return base if organization_id is None else f"{base}:{_part(organization_id)}"
