"""Текущий сотрудник: профиль, лента, каналы."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query

from src.api.dependencies import Container, CurrentActor, Uow
from src.constants import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from src.db import enums as e
from src.schemas.common import OkResponse
from src.schemas.tenancy import (
    ChannelOut,
    EmailChannelRequest,
    LinkCodeOut,
    LinkCodeRequest,
    MeOut,
    NotificationOut,
    SubordinateOut,
)

router = APIRouter(prefix="/me", tags=["me"])


@router.get("", response_model=MeOut)
async def me(actor: CurrentActor, uow_factory: Uow) -> MeOut:
    async with uow_factory() as uow:
        employee = await uow.employees.get_by_id(actor.employee_id)
        organization = await uow.organizations.get_by_id(actor.organization_id)
        assert employee is not None and organization is not None  # noqa: S101  # актор построен по этой строке
        channels = await uow.channels.active_for(actor.employee_id)
        return MeOut(
            employee_id=employee.id,
            organization_id=organization.id,
            organization_slug=organization.slug,
            organization_name=organization.name,
            organization_timezone=organization.timezone,
            full_name=employee.full_name,
            role=employee.role,
            is_schedulable=employee.is_schedulable,
            status=employee.status,
            login=employee.login,
            channels=[ChannelOut.model_validate(c) for c in channels],
        )


@router.get("/notifications", response_model=list[NotificationOut])
async def notifications(
    actor: CurrentActor,
    uow_factory: Uow,
    container: Container,
    unread: bool = False,
    limit: int = Query(DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
) -> list[NotificationOut]:
    async with uow_factory() as uow:
        items = await container.notifications.feed(uow, actor, unread_only=unread, limit=limit)
        return [NotificationOut.model_validate(n) for n in items]


@router.post("/notifications/{notification_id}/read", response_model=OkResponse)
async def read_notification(
    notification_id: UUID, actor: CurrentActor, uow_factory: Uow, container: Container
) -> OkResponse:
    async with uow_factory() as uow:
        await container.notifications.mark_read(uow, actor, notification_id)
    return OkResponse()


@router.post("/channels/link-code", response_model=LinkCodeOut, status_code=201)
async def link_code(body: LinkCodeRequest, actor: CurrentActor, uow_factory: Uow, container: Container) -> LinkCodeOut:
    async with uow_factory() as uow:
        code = await container.tenancy.issue_link_code(uow, actor, body.kind)
        return LinkCodeOut.model_validate(code)


@router.put("/channels/email", response_model=ChannelOut)
async def set_email(
    body: EmailChannelRequest, actor: CurrentActor, uow_factory: Uow, container: Container
) -> ChannelOut:
    async with uow_factory() as uow:
        channel = await container.tenancy.set_email(uow, actor, body.address)
        return ChannelOut.model_validate(channel)


@router.delete("/channels/{kind}", response_model=OkResponse)
async def delete_channel(
    kind: e.ChannelKind, actor: CurrentActor, uow_factory: Uow, container: Container
) -> OkResponse:
    async with uow_factory() as uow:
        await container.tenancy.remove_channel(uow, actor, kind)
    return OkResponse()


@router.get("/subordinates", response_model=list[SubordinateOut])
async def subordinates(actor: CurrentActor, uow_factory: Uow, container: Container) -> list[SubordinateOut]:
    async with uow_factory() as uow:
        rows = await container.tenancy.subordinates(uow, actor)
        return [
            SubordinateOut(
                employee_id=employee.id,
                full_name=employee.full_name,
                phone=employee.phone,
                status=employee.status,
                is_schedulable=employee.is_schedulable,
                team_id=team.id,
                team_name=team.name,
                joined_at=member.joined_at,
            )
            for team, member, employee in rows
        ]
