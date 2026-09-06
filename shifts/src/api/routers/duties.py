"""Наряды команды: чтение мест по дням и отмена наряда."""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Query

from src.api.dependencies import Container, CurrentActor, Uow
from src.api.routers._time import range_for
from src.schemas.seats import DutyCancelOut, SeatOut

router = APIRouter(prefix="/duties", tags=["duties"])


@router.get("", response_model=list[SeatOut])
async def list_duties(
    actor: CurrentActor,
    uow_factory: Uow,
    container: Container,
    from_: date = Query(alias="from"),
    to: date = Query(),
    team_id: UUID | None = None,
    site_id: UUID | None = None,
) -> list[SeatOut]:
    async with uow_factory() as uow:
        start, end = await range_for(uow, actor, from_, to)
        views = await container.staffing.list_duty_seats(
            uow, actor, start=start, end=end, team_id=team_id, site_id=site_id
        )
        return [SeatOut.model_validate(asdict(v)) for v in views]


@router.post("/{duty_id}/cancel", response_model=DutyCancelOut)
async def cancel_duty(duty_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container) -> DutyCancelOut:
    async with uow_factory() as uow:
        duty = await container.staffing.cancel_duty(uow, actor, duty_id)
        return DutyCancelOut.model_validate(duty)
