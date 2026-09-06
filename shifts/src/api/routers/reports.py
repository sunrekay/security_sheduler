"""Сводки владельца."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, Response

from src.api.dependencies import Container, CurrentActor, Uow

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/staffing")
async def staffing(
    actor: CurrentActor,
    uow_factory: Uow,
    container: Container,
    from_: date = Query(alias="from"),
    to: date = Query(),
    team_id: UUID | None = None,
    site_id: UUID | None = None,
) -> list[dict[str, Any]]:
    async with uow_factory() as uow:
        return await container.reporting.staffing(uow, actor, start=from_, end=to, team_id=team_id, site_id=site_id)


@router.get("/absences")
async def absences(
    actor: CurrentActor, uow_factory: Uow, container: Container, from_: date = Query(alias="from"), to: date = Query()
) -> list[dict[str, Any]]:
    async with uow_factory() as uow:
        return await container.reporting.absences(uow, actor, start=from_, end=to)


@router.get("/searches")
async def searches(
    actor: CurrentActor, uow_factory: Uow, container: Container, from_: date = Query(alias="from"), to: date = Query()
) -> dict[str, Any]:
    async with uow_factory() as uow:
        return await container.reporting.searches(uow, actor, start=from_, end=to)


@router.get("/hours")
async def hours(
    actor: CurrentActor,
    uow_factory: Uow,
    container: Container,
    period: date = Query(description="любая дата учётного периода"),
    format: str = Query("json", pattern="^(json|xlsx)$"),
) -> Response:
    async with uow_factory() as uow:
        rows = await container.reporting.hours(uow, actor, period_date=period)
    if format == "xlsx":
        return Response(
            container.reporting.hours_xlsx(rows),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="hours-{period.isoformat()}.xlsx"'},
        )
    import json

    return Response(json.dumps(rows, ensure_ascii=False), media_type="application/json")
