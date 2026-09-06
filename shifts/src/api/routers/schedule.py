"""Шаблоны и назначения графика — администратор."""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Query

from src.api.dependencies import Container, CurrentActor, Uow
from src.db import dto
from src.schemas.staffing import (
    AssignmentCreate,
    AssignmentOut,
    AssignmentPatch,
    ExceptionAppliedOut,
    ExceptionPut,
    PlanDayOut,
    TemplateCreate,
    TemplateOut,
    TemplatePatch,
    WindowCatalogOut,
)

router = APIRouter(tags=["schedule"])


@router.get("/schedule-templates", response_model=list[TemplateOut])
async def list_templates(actor: CurrentActor, uow_factory: Uow, container: Container) -> list[TemplateOut]:
    async with uow_factory() as uow:
        return [TemplateOut.model_validate(t) for t in await container.staffing.list_templates(uow, actor)]


@router.post("/schedule-templates", response_model=TemplateOut, status_code=201)
async def create_template(
    body: TemplateCreate, actor: CurrentActor, uow_factory: Uow, container: Container
) -> TemplateOut:
    async with uow_factory() as uow:
        template = await container.staffing.create_template(uow, actor, name=body.name, cycle=body.cycle)
        return TemplateOut.model_validate(template)


@router.patch("/schedule-templates/{template_id}", response_model=TemplateOut)
async def patch_template(
    template_id: UUID, body: TemplatePatch, actor: CurrentActor, uow_factory: Uow, container: Container
) -> TemplateOut:
    async with uow_factory() as uow:
        template = await container.staffing.update_template(
            uow, actor, template_id, dto.UpdateScheduleTemplateDTO(**body.model_dump(exclude_unset=True))
        )
        return TemplateOut.model_validate(template)


@router.get("/schedule-assignments", response_model=list[AssignmentOut])
async def list_assignments(actor: CurrentActor, uow_factory: Uow, container: Container) -> list[AssignmentOut]:
    async with uow_factory() as uow:
        return [AssignmentOut.model_validate(a) for a in await container.staffing.list_assignments(uow, actor)]


@router.post("/schedule-assignments", response_model=AssignmentOut, status_code=201)
async def create_assignment(
    body: AssignmentCreate, actor: CurrentActor, uow_factory: Uow, container: Container
) -> AssignmentOut:
    async with uow_factory() as uow:
        assignment = await container.staffing.create_assignment(uow, actor, **body.model_dump())
        return AssignmentOut.model_validate(assignment)


@router.patch("/schedule-assignments/{assignment_id}", response_model=AssignmentOut)
async def end_assignment(
    assignment_id: UUID, body: AssignmentPatch, actor: CurrentActor, uow_factory: Uow, container: Container
) -> AssignmentOut:
    async with uow_factory() as uow:
        assignment = await container.staffing.end_assignment(uow, actor, assignment_id, body.valid_to)
        return AssignmentOut.model_validate(assignment)


@router.get("/shift-windows", response_model=list[WindowCatalogOut])
async def list_windows(actor: CurrentActor, uow_factory: Uow, container: Container) -> list[WindowCatalogOut]:
    """Каталог окон организации для конструктора графика (ADR 0024)."""
    async with uow_factory() as uow:
        return [WindowCatalogOut.model_validate(asdict(v)) for v in await container.staffing.list_windows(uow, actor)]


@router.get("/schedule-assignments/{assignment_id}/plan", response_model=list[PlanDayOut])
async def assignment_plan(
    assignment_id: UUID,
    actor: CurrentActor,
    uow_factory: Uow,
    container: Container,
    from_: date = Query(alias="from"),
    to: date = Query(),
) -> list[PlanDayOut]:
    """План назначения по дням: цикл, правки, время смен и уже созданные места."""
    async with uow_factory() as uow:
        views = await container.staffing.assignment_plan(uow, actor, assignment_id, start=from_, end=to)
        return [PlanDayOut.model_validate(asdict(v)) for v in views]


@router.put("/schedule-assignments/{assignment_id}/exceptions/{day}", response_model=ExceptionAppliedOut)
async def set_exception(
    assignment_id: UUID, day: date, body: ExceptionPut, actor: CurrentActor, uow_factory: Uow, container: Container
) -> ExceptionAppliedOut:
    """Правка одного дня: окно вместо цикла или выходной (`window_code: null`)."""
    async with uow_factory() as uow:
        applied = await container.staffing.set_exception(
            uow, actor, assignment_id, day, window_code=body.window_code, comment=body.comment
        )
        return ExceptionAppliedOut.model_validate(asdict(applied))


@router.delete("/schedule-assignments/{assignment_id}/exceptions/{day}", response_model=ExceptionAppliedOut)
async def drop_exception(
    assignment_id: UUID, day: date, actor: CurrentActor, uow_factory: Uow, container: Container
) -> ExceptionAppliedOut:
    """Возврат дня к циклу шаблона."""
    async with uow_factory() as uow:
        applied = await container.staffing.drop_exception(uow, actor, assignment_id, day)
        return ExceptionAppliedOut.model_validate(asdict(applied))
