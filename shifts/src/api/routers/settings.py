"""Настройки организации и политика правил."""

from __future__ import annotations

from fastapi import APIRouter

from src.api.dependencies import Container, CurrentActor, Uow
from src.db import dto
from src.schemas.tenancy import PolicyOut, PolicyPatch, SettingsOut, SettingsPatch

router = APIRouter(prefix="/organization", tags=["organization"])


@router.get("/settings", response_model=SettingsOut)
async def get_settings(actor: CurrentActor, uow_factory: Uow, container: Container) -> SettingsOut:
    async with uow_factory() as uow:
        return SettingsOut.model_validate(await container.tenancy.get_settings(uow, actor))


@router.put("/settings", response_model=SettingsOut)
async def put_settings(body: SettingsPatch, actor: CurrentActor, uow_factory: Uow, container: Container) -> SettingsOut:
    async with uow_factory() as uow:
        updated = await container.tenancy.update_settings(
            uow, actor, dto.UpdateOrganizationSettingsDTO(**body.model_dump(exclude_unset=True))
        )
        return SettingsOut.model_validate(updated)


@router.get("/labor-policy", response_model=PolicyOut)
async def get_policy(actor: CurrentActor, uow_factory: Uow, container: Container) -> PolicyOut:
    async with uow_factory() as uow:
        return PolicyOut.model_validate(await container.tenancy.get_policy(uow, actor))


@router.put("/labor-policy", response_model=PolicyOut)
async def put_policy(body: PolicyPatch, actor: CurrentActor, uow_factory: Uow, container: Container) -> PolicyOut:
    async with uow_factory() as uow:
        updated = await container.tenancy.update_policy(
            uow, actor, dto.UpdateLaborPolicyDTO(**body.model_dump(exclude_unset=True))
        )
        return PolicyOut.model_validate(updated)
