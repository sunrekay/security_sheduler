"""Сотрудники, логины, допуски — администратор."""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Query

from src.api.dependencies import Container, CurrentActor, Uow
from src.api.routers._time import range_for
from src.constants import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from src.db import dto, enums as e
from src.schemas.common import OkResponse
from src.schemas.seats import SeatOut
from src.schemas.staffing import ClearanceCreate, ClearanceOut
from src.schemas.tenancy import (
    EmployeeCreate,
    EmployeeOut,
    EmployeePage,
    EmployeePatch,
    EmployeeSummaryOut,
    LoginIssueRequest,
    LoginIssueResponse,
    PasswordResetRequest,
    PasswordResetResponse,
)

router = APIRouter(prefix="/employees", tags=["employees"])


def _out(employee: object) -> EmployeeOut:
    out = EmployeeOut.model_validate(employee)
    out.has_login = getattr(employee, "idp_subject", None) is not None
    return out


@router.get("", response_model=EmployeePage)
async def list_employees(
    actor: CurrentActor,
    uow_factory: Uow,
    container: Container,
    role: e.EmployeeRole | None = None,
    status: e.EmployeeStatus | None = None,
    cursor: UUID | None = None,
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
) -> EmployeePage:
    async with uow_factory() as uow:
        items = await container.tenancy.list_employees(
            uow, actor, role=role, status=status, after=cursor, limit=limit + 1
        )
        page = items[:limit]
        return EmployeePage(items=[_out(x) for x in page], next_cursor=page[-1].id if len(items) > limit else None)


@router.post("", response_model=EmployeeOut, status_code=201)
async def create_employee(
    body: EmployeeCreate, actor: CurrentActor, uow_factory: Uow, container: Container
) -> EmployeeOut:
    async with uow_factory() as uow:
        employee = await container.tenancy.create_employee(
            uow, actor, dto.CreateEmployeeDTO(organization_id=actor.organization_id, **body.model_dump())
        )
        return _out(employee)


@router.get("/{employee_id}", response_model=EmployeeOut)
async def get_employee(employee_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container) -> EmployeeOut:
    async with uow_factory() as uow:
        return _out(await container.tenancy.get_employee(uow, actor, employee_id))


@router.patch("/{employee_id}", response_model=EmployeeOut)
async def patch_employee(
    employee_id: UUID, body: EmployeePatch, actor: CurrentActor, uow_factory: Uow, container: Container
) -> EmployeeOut:
    async with uow_factory() as uow:
        employee = await container.tenancy.update_employee(
            uow, actor, employee_id, dto.UpdateEmployeeDTO(**body.model_dump(exclude_unset=True))
        )
        return _out(employee)


@router.post("/{employee_id}/login", response_model=LoginIssueResponse, status_code=201)
async def issue_login(
    employee_id: UUID, body: LoginIssueRequest, actor: CurrentActor, uow_factory: Uow, container: Container
) -> LoginIssueResponse:
    async with uow_factory() as uow:
        employee, password = await container.tenancy.issue_login(uow, actor, employee_id, body.login, body.password)
        organization = await uow.organizations.get_by_id(actor.organization_id)
        slug = organization.slug if organization else ""
        return LoginIssueResponse(employee=_out(employee), username=f"{slug}.{body.login}", password=password)


@router.post("/{employee_id}/login/reset-password", response_model=PasswordResetResponse)
async def reset_password(
    employee_id: UUID,
    actor: CurrentActor,
    uow_factory: Uow,
    container: Container,
    body: PasswordResetRequest | None = None,
) -> PasswordResetResponse:
    async with uow_factory() as uow:
        password = await container.tenancy.reset_password(uow, actor, employee_id, body.password if body else None)
        return PasswordResetResponse(password=password)


@router.get("/{employee_id}/clearances", response_model=list[ClearanceOut])
async def list_clearances(
    employee_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container
) -> list[ClearanceOut]:
    async with uow_factory() as uow:
        await container.tenancy.get_employee(uow, actor, employee_id)
        return [ClearanceOut.model_validate(c) for c in await uow.clearances.active_for_employee(employee_id)]


@router.post("/{employee_id}/clearances/{site_id}", response_model=ClearanceOut, status_code=201)
async def grant_clearance(
    employee_id: UUID, site_id: UUID, body: ClearanceCreate, actor: CurrentActor, uow_factory: Uow, container: Container
) -> ClearanceOut:
    async with uow_factory() as uow:
        grant = await container.staffing.grant_clearance(
            uow, actor, employee_id=employee_id, site_id=site_id, granted_at=body.granted_at, expires_at=body.expires_at
        )
        return ClearanceOut.model_validate(grant.clearance).model_copy(update={"restored_seats": grant.restored_seats})


@router.delete("/{employee_id}/clearances/{site_id}", response_model=OkResponse)
async def revoke_clearance(
    employee_id: UUID, site_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container
) -> OkResponse:
    async with uow_factory() as uow:
        await container.staffing.revoke_clearance(uow, actor, employee_id=employee_id, site_id=site_id)
    return OkResponse()


@router.get("/{employee_id}/seats", response_model=list[SeatOut])
async def employee_seats(
    employee_id: UUID,
    actor: CurrentActor,
    uow_factory: Uow,
    container: Container,
    from_: date = Query(alias="from"),
    to: date = Query(),
) -> list[SeatOut]:
    """График сотрудника для командира (свой состав) и администратора."""
    async with uow_factory() as uow:
        start, end = await range_for(uow, actor, from_, to)
        views = await container.staffing.list_employee_seats(uow, actor, employee_id, start=start, end=end)
        return [SeatOut.model_validate(asdict(v)) for v in views]


@router.get("/{employee_id}/summary", response_model=EmployeeSummaryOut)
async def employee_summary(
    employee_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container
) -> EmployeeSummaryOut:
    async with uow_factory() as uow:
        summary = await container.staffing.employee_summary(uow, actor, employee_id)
        return EmployeeSummaryOut.model_validate(asdict(summary))
