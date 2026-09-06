"""Поиски: список, детали с кандидатами и предложениями, остановка."""

from __future__ import annotations

from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter, Query

from src.api.dependencies import Container, CurrentActor, Uow
from src.constants import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from src.db import enums as e
from src.schemas.seats import CandidateOut, OfferOut, SearchDetailOut, SearchOut

router = APIRouter(prefix="/searches", tags=["searches"])


@router.get("", response_model=list[SearchOut])
async def list_searches(
    actor: CurrentActor,
    uow_factory: Uow,
    container: Container,
    state: e.SearchState | None = None,
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
) -> list[SearchOut]:
    async with uow_factory() as uow:
        return [
            SearchOut.model_validate(asdict(v))
            for v in await container.outreach.list_searches(uow, actor, state=state, limit=limit)
        ]


@router.get("/{search_id}", response_model=SearchDetailOut)
async def get_search(search_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container) -> SearchDetailOut:
    async with uow_factory() as uow:
        detail = await container.outreach.get_search(uow, actor, search_id)
        return SearchDetailOut(  # ADR 0016: имена рядом с идентификаторами
            search=SearchOut.model_validate(asdict(detail.search)),
            candidates=[
                CandidateOut.model_validate(c).model_copy(update={"employee_name": detail.names.get(c.employee_id)})
                for c in detail.candidates
            ],
            offers=[
                OfferOut.model_validate(o).model_copy(update={"employee_name": detail.names.get(o.employee_id)})
                for o in detail.offers
            ],
        )


@router.post("/{search_id}/stop", response_model=SearchOut)
async def stop_search(search_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container) -> SearchOut:
    async with uow_factory() as uow:
        return SearchOut.model_validate(await container.outreach.stop_search(uow, actor, search_id))
