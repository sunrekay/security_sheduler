"""trace_id через ContextVar: выставляют и сбрасывают только границы процесса."""

from __future__ import annotations

from contextvars import ContextVar
from uuid import uuid4

trace_id_ctx: ContextVar[str] = ContextVar("trace_id", default="-")


def new_trace_id() -> str:
    return uuid4().hex


def log_fields(**fields: object) -> dict[str, object]:
    """extra= для логов слоёв: всегда содержит trace_id, kwargs — структурные теги."""
    return {"trace_id": trace_id_ctx.get(), **fields}
