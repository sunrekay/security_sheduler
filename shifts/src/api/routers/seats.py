"""Операции с местом: доска, свои места, подтверждение, отказ, бронирование, невыход, назначение, факт выхода."""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Query

from src.api.dependencies import Container, CurrentActor, Uow
from src.api.routers._time import range_for
from src.schemas.seats import (
    AbsenceRequest,
    AbsenceResponse,
    AssignableOut,
    AssignRequest,
    AttendanceRequest,
    AttendanceResponse,
    BookRequest,
    ConfirmRequest,
    SearchOut,
    SeatDetailOut,
    SeatOut,
    VersionOut,
)
from src.services.views import version_views

router = APIRouter(prefix="/seats", tags=["seats"])


def _seat(view: object) -> SeatOut:
    return SeatOut.model_validate(asdict(view))  # type: ignore[call-overload]  # dataclass SeatView


@router.get("/mine", response_model=list[SeatOut])
async def mine(
    actor: CurrentActor, uow_factory: Uow, container: Container, from_: date = Query(alias="from"), to: date = Query()
) -> list[SeatOut]:
    async with uow_factory() as uow:
        start, end = await range_for(uow, actor, from_, to)
        return [_seat(v) for v in await container.staffing.list_my_seats(uow, actor, start=start, end=end)]


@router.get("/open", response_model=list[SeatOut])
async def board(
    actor: CurrentActor, uow_factory: Uow, container: Container, from_: date = Query(alias="from"), to: date = Query()
) -> list[SeatOut]:
    async with uow_factory() as uow:
        start, end = await range_for(uow, actor, from_, to)
        return [_seat(v) for v in await container.staffing.board(uow, actor, start=start, end=end)]


@router.get("/{seat_id}/assignable", response_model=list[AssignableOut])
async def assignable(seat_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container) -> list[AssignableOut]:
    async with uow_factory() as uow:
        rows = await container.staffing.assignable_for_seat(uow, actor, seat_id)
        return [AssignableOut.model_validate(asdict(v)) for v in rows]


@router.get("/{seat_id}", response_model=SeatDetailOut)
async def get_seat(seat_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container) -> SeatDetailOut:
    async with uow_factory() as uow:
        view, history = await container.staffing.get_seat(uow, actor, seat_id)
        data = asdict(view)
        data["history"] = [asdict(v) for v in await version_views(uow, history)]
        return SeatDetailOut.model_validate(data)


@router.get("/{seat_id}/versions", response_model=list[VersionOut])
async def versions(seat_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container) -> list[VersionOut]:
    async with uow_factory() as uow:
        _, history = await container.staffing.get_seat(uow, actor, seat_id)
        return [VersionOut.model_validate(asdict(v)) for v in await version_views(uow, history)]


@router.post("/{seat_id}/confirm", response_model=SeatOut)
async def confirm(
    seat_id: UUID, body: ConfirmRequest, actor: CurrentActor, uow_factory: Uow, container: Container
) -> SeatOut:
    async with uow_factory() as uow:
        return _seat(await container.staffing.confirm(uow, actor, seat_id, body.base_version_no))


@router.post("/{seat_id}/decline", response_model=AbsenceResponse)
async def decline(
    seat_id: UUID, body: AbsenceRequest, actor: CurrentActor, uow_factory: Uow, container: Container
) -> AbsenceResponse:
    async with uow_factory() as uow:
        view, search = await container.staffing.decline(
            uow,
            actor,
            seat_id,
            base_version_no=body.base_version_no,
            reason_code=body.reason_code,
            comment=body.comment,
        )
        return AbsenceResponse(seat=_seat(view), search=SearchOut.model_validate(search) if search else None)


@router.post("/{seat_id}/book", response_model=SeatOut)
async def book(
    seat_id: UUID, body: BookRequest, actor: CurrentActor, uow_factory: Uow, container: Container
) -> SeatOut:
    async with uow_factory() as uow:
        return _seat(await container.staffing.book(uow, actor, seat_id, body.base_version_no))


@router.post("/{seat_id}/absence", response_model=AbsenceResponse)
async def absence(
    seat_id: UUID, body: AbsenceRequest, actor: CurrentActor, uow_factory: Uow, container: Container
) -> AbsenceResponse:
    async with uow_factory() as uow:
        view, search = await container.staffing.report_absence(
            uow,
            actor,
            seat_id,
            base_version_no=body.base_version_no,
            reason_code=body.reason_code,
            comment=body.comment,
        )
        return AbsenceResponse(seat=_seat(view), search=SearchOut.model_validate(search) if search else None)


@router.post("/{seat_id}/assign", response_model=SeatOut)
async def assign(
    seat_id: UUID, body: AssignRequest, actor: CurrentActor, uow_factory: Uow, container: Container
) -> SeatOut:
    async with uow_factory() as uow:
        return _seat(
            await container.staffing.assign(
                uow,
                actor,
                seat_id,
                base_version_no=body.base_version_no,
                employee_id=body.employee_id,
                comment=body.comment,
            )
        )


@router.post("/{seat_id}/attendance", response_model=AttendanceResponse)
async def attendance(
    seat_id: UUID, body: AttendanceRequest, actor: CurrentActor, uow_factory: Uow, container: Container
) -> AttendanceResponse:
    async with uow_factory() as uow:
        view, replacement = await container.staffing.attendance(
            uow,
            actor,
            seat_id,
            base_version_no=body.base_version_no,
            result=body.result,
            search_replacement=body.search_replacement,
            comment=body.comment,
        )
        return AttendanceResponse(seat=_seat(view), replacement=_seat(replacement) if replacement else None)


@router.post("/{seat_id}/search", response_model=SearchOut, status_code=201)
async def start_search(seat_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container) -> SearchOut:
    async with uow_factory() as uow:
        return SearchOut.model_validate(await container.outreach.start_search(uow, actor, seat_id))
