"""Объекты, ресурсы и окна смен — администратор."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from src.api.dependencies import Container, CurrentActor, Uow
from src.db import dto
from src.schemas.staffing import (
    ResourceCreate,
    ResourceOut,
    ResourcePatch,
    SiteCreate,
    SiteOut,
    SitePatch,
    WindowOut,
    WindowsPut,
)

router = APIRouter(tags=["sites"])


@router.get("/sites", response_model=list[SiteOut])
async def list_sites(actor: CurrentActor, uow_factory: Uow, container: Container) -> list[SiteOut]:
    async with uow_factory() as uow:
        return [SiteOut.model_validate(s) for s in await container.staffing.list_sites(uow, actor)]


@router.post("/sites", response_model=SiteOut, status_code=201)
async def create_site(body: SiteCreate, actor: CurrentActor, uow_factory: Uow, container: Container) -> SiteOut:
    async with uow_factory() as uow:
        site = await container.staffing.create_site(
            uow, actor, name=body.name, address=body.address, timezone=body.timezone
        )
        return SiteOut.model_validate(site)


@router.patch("/sites/{site_id}", response_model=SiteOut)
async def patch_site(
    site_id: UUID, body: SitePatch, actor: CurrentActor, uow_factory: Uow, container: Container
) -> SiteOut:
    async with uow_factory() as uow:
        site = await container.staffing.update_site(
            uow, actor, site_id, dto.UpdateSiteDTO(**body.model_dump(exclude_unset=True))
        )
        return SiteOut.model_validate(site)


@router.get("/resources", response_model=list[ResourceOut])
async def list_resources(
    actor: CurrentActor, uow_factory: Uow, container: Container, site_id: UUID | None = None
) -> list[ResourceOut]:
    async with uow_factory() as uow:
        return [
            ResourceOut.model_validate(r) for r in await container.staffing.list_resources(uow, actor, site_id=site_id)
        ]


@router.post("/resources", response_model=ResourceOut, status_code=201)
async def create_resource(
    body: ResourceCreate, actor: CurrentActor, uow_factory: Uow, container: Container
) -> ResourceOut:
    async with uow_factory() as uow:
        resource = await container.staffing.create_resource(
            uow,
            actor,
            site_id=body.site_id,
            kind=body.kind,
            name=body.name,
            headcount=body.headcount,
            team_id=body.team_id,
        )
        return ResourceOut.model_validate(resource)


@router.patch("/resources/{resource_id}", response_model=ResourceOut)
async def patch_resource(
    resource_id: UUID, body: ResourcePatch, actor: CurrentActor, uow_factory: Uow, container: Container
) -> ResourceOut:
    async with uow_factory() as uow:
        resource = await container.staffing.update_resource(
            uow, actor, resource_id, dto.UpdateResourceDTO(**body.model_dump(exclude_unset=True))
        )
        return ResourceOut.model_validate(resource)


@router.get("/resources/{resource_id}/windows", response_model=list[WindowOut])
async def list_windows(resource_id: UUID, _actor: CurrentActor, uow_factory: Uow) -> list[WindowOut]:
    async with uow_factory() as uow:
        return [WindowOut.model_validate(w) for w in await uow.windows.active_for(resource_id)]


@router.put("/resources/{resource_id}/windows", response_model=list[WindowOut])
async def put_windows(
    resource_id: UUID, body: WindowsPut, actor: CurrentActor, uow_factory: Uow, container: Container
) -> list[WindowOut]:
    async with uow_factory() as uow:
        windows = await container.staffing.set_windows(
            uow,
            actor,
            resource_id,
            [
                dto.CreateShiftWindowDTO(
                    organization_id=actor.organization_id,
                    resource_id=resource_id,
                    code=w.code,
                    starts_local=w.starts_local,
                    duration_minutes=w.duration_minutes,
                    paid_minutes=w.paid_minutes,
                )
                for w in body.windows
            ],
        )
        return [WindowOut.model_validate(w) for w in windows]
