"""Команды: состав и ресурсы."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from src.api.dependencies import Container, CurrentActor, Uow
from src.db import dto
from src.schemas.common import OkResponse
from src.schemas.staffing import ResourceOut
from src.schemas.tenancy import TeamCreate, TeamMemberOut, TeamOut, TeamPatch, TeamResourcesRequest

router = APIRouter(prefix="/teams", tags=["teams"])


@router.get("", response_model=list[TeamOut])
async def list_teams(actor: CurrentActor, uow_factory: Uow, container: Container) -> list[TeamOut]:
    async with uow_factory() as uow:
        return [TeamOut.model_validate(t) for t in await container.tenancy.list_teams(uow, actor)]


@router.post("", response_model=TeamOut, status_code=201)
async def create_team(body: TeamCreate, actor: CurrentActor, uow_factory: Uow, container: Container) -> TeamOut:
    async with uow_factory() as uow:
        team = await container.tenancy.create_team(uow, actor, name=body.name, commander_id=body.commander_id)
        return TeamOut.model_validate(team)


@router.patch("/{team_id}", response_model=TeamOut)
async def patch_team(
    team_id: UUID, body: TeamPatch, actor: CurrentActor, uow_factory: Uow, container: Container
) -> TeamOut:
    async with uow_factory() as uow:
        team = await container.tenancy.update_team(
            uow, actor, team_id, dto.UpdateTeamDTO(**body.model_dump(exclude_unset=True))
        )
        return TeamOut.model_validate(team)


@router.get("/{team_id}/members", response_model=list[TeamMemberOut])
async def members(team_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container) -> list[TeamMemberOut]:
    async with uow_factory() as uow:
        return [TeamMemberOut.model_validate(m) for m in await container.tenancy.team_members(uow, actor, team_id)]


@router.post("/{team_id}/members/{employee_id}", response_model=TeamMemberOut, status_code=201)
async def add_member(
    team_id: UUID, employee_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container
) -> TeamMemberOut:
    async with uow_factory() as uow:
        member = await container.tenancy.add_member(uow, actor, team_id, employee_id)
        return TeamMemberOut.model_validate(member)


@router.delete("/{team_id}/members/{employee_id}", response_model=OkResponse)
async def remove_member(
    team_id: UUID, employee_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container
) -> OkResponse:
    async with uow_factory() as uow:
        await container.tenancy.remove_member(uow, actor, team_id, employee_id)
    return OkResponse()


@router.put("/{team_id}/resources", response_model=list[ResourceOut])
async def set_resources(
    team_id: UUID, body: TeamResourcesRequest, actor: CurrentActor, uow_factory: Uow, container: Container
) -> list[ResourceOut]:
    async with uow_factory() as uow:
        resources = await container.tenancy.set_team_resources(uow, actor, team_id, body.resource_ids)
        return [ResourceOut.model_validate(r) for r in resources]
