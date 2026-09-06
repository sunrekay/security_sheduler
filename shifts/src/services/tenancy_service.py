"""Организации, настройки, политика, сотрудники и логины, каналы, команды. docs/shifts/tenancy.md."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sched_services import utc_now
from src.constants import LINK_CODE_TTL_MINUTES
from src.db import dto, enums as e, models as m
from src.db.uow import ShiftsUnitOfWork
from src.exceptions import (
    AlreadyExistsError,
    DomainValidationError,
    ForbiddenError,
    LoginExistsError,
    NotFoundError,
    ServiceUnavailableError,
)
from src.infra.identity import IdentityAdminPort
from src.services.common import (
    Actor,
    new_link_code,
    new_password,
    require_admin,
    require_team_scope,
    unique_guard,
    validate_password,
)
from src.services.events import Aggregate, EventType
from src.services.outreach_service import OutreachService
from src.services.schedule import zone
from src.services.seat_engine import SeatEngine

STATUS_REASONS = {
    e.EmployeeStatus.ON_LEAVE: e.ReasonCode.ON_LEAVE,
    e.EmployeeStatus.SUSPENDED: e.ReasonCode.SUSPENDED,
    e.EmployeeStatus.DISMISSED: e.ReasonCode.DISMISSED,
}
DEFERRED_MODES = (e.SearchMode.MESSENGER, e.SearchMode.FULL)


LINK_CODE_ATTEMPTS = 5  # шестизначный код: при < 1000 активных кодов пять коллизий подряд практически исключены


class TenancyService:
    """Провизия организаций — под bypass RLS; всё остальное в контексте организации актора."""

    def __init__(
        self,
        identity: IdentityAdminPort,
        engine: SeatEngine,
        outreach: OutreachService,
        *,
        provisioning: IdentityAdminPort | None = None,
    ) -> None:
        self._identity = identity  # клиент manage-users: логины, пароли, блокировки
        self._provisioning = provisioning  # клиент manage-realm: организации Keycloak, только у cron
        self._engine = engine
        self._outreach = outreach

    # ------------------------------------------------------------ организация

    async def provision_organization(
        self, uow: ShiftsUnitOfWork, *, slug: str, name: str, timezone: str
    ) -> m.Organization:
        """Организация, её настройки и политика со значениями по умолчанию, организация Keycloak."""
        zone(timezone)
        if self._provisioning is None:
            raise ServiceUnavailableError(
                "клиент provisioning Keycloak не настроен: нужен KEYCLOAK_PROVISIONING_CLIENT_SECRET"
            )
        if await uow.organizations.find_one(slug=slug) is not None:
            raise AlreadyExistsError("организация с таким slug есть", details={"field": "slug"})
        kc_org = await self._provisioning.create_organization(slug, name)
        organization = await uow.organizations.create(
            dto.CreateOrganizationDTO(slug=slug, name=name, timezone=timezone, keycloak_org_id=kc_org)
        )
        await uow.settings.create(dto.CreateOrganizationSettingsDTO(organization_id=organization.id))
        await uow.labor_policies.create(dto.CreateLaborPolicyDTO(organization_id=organization.id))
        return organization

    async def sync_organization_members(self, uow: ShiftsUnitOfWork, organization: m.Organization) -> int:
        """Keycloak 26 требует manage-realm для членства в организации, поэтому состав ведёт cron клиентом provisioning."""
        if self._provisioning is None:
            raise ServiceUnavailableError(
                "клиент provisioning Keycloak не настроен: нужен KEYCLOAK_PROVISIONING_CLIENT_SECRET"
            )
        if organization.keycloak_org_id is None:
            return 0
        present = await self._provisioning.list_members(organization.keycloak_org_id)
        added = 0
        for employee in await uow.employees.with_login(organization.id):
            assert employee.idp_subject is not None  # noqa: S101  # выборка по idp_subject IS NOT NULL
            if employee.idp_subject not in present:
                await self._provisioning.add_member(organization.keycloak_org_id, employee.idp_subject)
                added += 1
        return added

    async def get_settings(self, uow: ShiftsUnitOfWork, actor: Actor) -> m.OrganizationSettings:
        require_admin(actor)
        settings = await uow.settings.get_by_id(actor.organization_id)
        assert settings is not None  # noqa: S101  # создаются с организацией
        return settings

    async def update_settings(
        self, uow: ShiftsUnitOfWork, actor: Actor, patch: dto.UpdateOrganizationSettingsDTO
    ) -> m.OrganizationSettings:
        require_admin(actor)
        if patch.search_mode in DEFERRED_MODES:
            raise DomainValidationError("режимы messenger и full доступны с B-3, B-4")
        current = await uow.settings.get_by_id(actor.organization_id)
        assert current is not None  # noqa: S101  # создаются с организацией
        merged = {
            **{k: getattr(current, k) for k in patch.model_fields if k != "updated_by"},
            **patch.model_dump(exclude_unset=True),
        }
        if merged["confirmation_deadline_hours"] >= merged["confirmation_lead_hours"]:
            raise DomainValidationError("confirmation_deadline_hours должен быть меньше confirmation_lead_hours")
        if merged["escalate_before_hours"] >= merged["urgent_lead_hours"]:
            raise DomainValidationError("escalate_before_hours должен быть меньше urgent_lead_hours")
        diff = {
            k: {"from": str(getattr(current, k)), "to": str(v)} for k, v in patch.model_dump(exclude_unset=True).items()
        }
        updated = await uow.settings.update(
            actor.organization_id, patch.model_copy(update={"updated_by": actor.employee_id})
        )
        assert updated is not None  # noqa: S101  # найдены выше
        await self._audit(
            uow, actor, entity=e.AuditEntity.ORGANIZATION_SETTINGS, entity_id=actor.organization_id, diff=diff
        )
        return updated

    async def get_policy(self, uow: ShiftsUnitOfWork, actor: Actor) -> m.LaborPolicy:
        require_admin(actor)
        policy = await uow.labor_policies.get_by_id(actor.organization_id)
        assert policy is not None  # noqa: S101  # создаётся с организацией
        return policy

    async def update_policy(
        self, uow: ShiftsUnitOfWork, actor: Actor, patch: dto.UpdateLaborPolicyDTO
    ) -> m.LaborPolicy:
        require_admin(actor)
        current = await uow.labor_policies.get_by_id(actor.organization_id)
        assert current is not None  # noqa: S101  # создаётся с организацией
        diff = {
            k: {"from": str(getattr(current, k)), "to": str(v)} for k, v in patch.model_dump(exclude_unset=True).items()
        }
        updated = await uow.labor_policies.update(
            actor.organization_id, patch.model_copy(update={"updated_by": actor.employee_id})
        )
        assert updated is not None  # noqa: S101  # найдена выше
        await self._audit(uow, actor, entity=e.AuditEntity.LABOR_POLICY, entity_id=actor.organization_id, diff=diff)
        return updated

    async def _audit(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        *,
        entity: e.AuditEntity,
        entity_id: UUID,
        diff: dict[str, Any],
        action: str = "update",
    ) -> None:
        await uow.audit.create(
            dto.CreateAuditRecordDTO(
                organization_id=actor.organization_id,
                entity=entity,
                entity_id=entity_id,
                action=action,
                diff=diff,
                actor_employee_id=actor.employee_id,
            )
        )

    # ------------------------------------------------------------ сотрудники

    async def create_employee(self, uow: ShiftsUnitOfWork, actor: Actor, payload: dto.CreateEmployeeDTO) -> m.Employee:
        require_admin(actor)
        if payload.organization_id != actor.organization_id:
            raise DomainValidationError("organization_id не совпадает с организацией актора")
        if payload.role is e.EmployeeRole.OWNER and actor.role is not e.EmployeeRole.OWNER:
            raise DomainValidationError("владельца может завести только владелец")
        employee = await uow.employees.create(payload)
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.EMPLOYEE,
            entity_id=employee.id,
            diff={"full_name": {"to": payload.full_name}},
            action="create",
        )
        return employee

    async def list_employees(
        self,
        uow: ShiftsUnitOfWork,
        actor: Actor,
        *,
        role: e.EmployeeRole | None,
        status: e.EmployeeStatus | None,
        after: UUID | None,
        limit: int,
    ) -> list[m.Employee]:
        require_admin(actor)
        return await uow.employees.list_page(actor.organization_id, role=role, status=status, after=after, limit=limit)

    async def get_employee(self, uow: ShiftsUnitOfWork, actor: Actor, employee_id: UUID) -> m.Employee:
        require_admin(actor)
        employee = await uow.employees.get_in_org(actor.organization_id, employee_id)
        if employee is None:
            raise NotFoundError("employee")
        return employee

    async def update_employee(
        self, uow: ShiftsUnitOfWork, actor: Actor, employee_id: UUID, patch: dto.UpdateEmployeeDTO
    ) -> m.Employee:
        """Смена статуса на не active открывает будущие места и ставит employee.status_changed."""
        require_admin(actor)
        employee = await self.get_employee(uow, actor, employee_id)
        if patch.login is not None or patch.idp_subject is not None:
            raise DomainValidationError("логин меняется через выдачу логина")
        before = {k: getattr(employee, k) for k in patch.model_dump(exclude_unset=True)}
        updated = await uow.employees.update(employee_id, patch)
        assert updated is not None  # noqa: S101  # найден выше
        now = utc_now()
        if patch.status is not None and patch.status is not before.get("status"):
            if patch.status is not e.EmployeeStatus.ACTIVE:
                opened = await self._engine.open_future_seats(
                    uow,
                    employee_id=employee_id,
                    reason_code=STATUS_REASONS[patch.status],
                    actor_id=actor.employee_id,
                    now=now,
                )
                settings = await uow.settings.get_by_id(actor.organization_id)
                for seat, duty in opened:
                    await self._outreach.open_search_if_due(uow, seat, duty, settings, now)  # type: ignore[arg-type]  # настройки есть
            if patch.status is e.EmployeeStatus.DISMISSED:
                if updated.dismissed_at is None:
                    updated.dismissed_at = now.date()
                    await uow.session.flush()
                await self._revoke_clearances(uow, actor, employee_id, now)
            await uow.outbox.add(
                EventType.EMPLOYEE_STATUS_CHANGED,
                Aggregate.EMPLOYEE,
                employee_id,
                {"employee_id": str(employee_id), "status": patch.status.value},
                organization_id=actor.organization_id,
            )
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.EMPLOYEE,
            entity_id=employee_id,
            diff={k: {"from": str(v), "to": str(getattr(updated, k))} for k, v in before.items()},
        )
        return updated

    async def _revoke_clearances(self, uow: ShiftsUnitOfWork, actor: Actor, employee_id: UUID, now: datetime) -> int:
        """Увольнение снимает действующие допуски (ADR 0023); места уже открыты сменой статуса (I17)."""
        active = await uow.clearances.active_for_employee(employee_id)
        for clearance in active:
            await uow.clearances.update(clearance.id, dto.UpdateClearanceDTO(revoked_at=now))
            await self._audit(
                uow,
                actor,
                entity=e.AuditEntity.CLEARANCE,
                entity_id=clearance.id,
                action="delete",
                diff={"site_id": {"from": str(clearance.site_id)}, "reason": {"to": "dismissed"}},
            )
        return len(active)

    async def issue_login(
        self, uow: ShiftsUnitOfWork, actor: Actor, employee_id: UUID, login: str, password: str | None = None
    ) -> tuple[m.Employee, str]:
        """Синхронно: пользователь Keycloak, затем запись; повтор с тем же именем находит существующего.

        Пароль задаёт администратор (логин и пароль выдаются сотруднику вместе); без него — сгенерированный.
        """
        require_admin(actor)
        employee = await self.get_employee(uow, actor, employee_id)
        if employee.login is not None:
            raise LoginExistsError("у сотрудника уже есть логин")
        organization = await uow.organizations.get_by_id(actor.organization_id)
        assert organization is not None  # noqa: S101  # актор принадлежит организации
        username = f"{organization.slug}.{login}"
        password = validate_password(password) if password is not None else new_password()
        subject = await self._identity.find_user(username)
        if subject is None:
            subject = await self._identity.create_user(username, password)  # членство добавит sync_organization_members
        else:
            await self._identity.set_password(subject, password)
        async with unique_guard(uow, "login", "логин занят в организации"):
            updated = await uow.employees.update(employee_id, dto.UpdateEmployeeDTO(login=login, idp_subject=subject))
        assert updated is not None  # noqa: S101  # найден выше
        await self._audit(
            uow, actor, entity=e.AuditEntity.EMPLOYEE, entity_id=employee_id, diff={"login": {"to": login}}
        )
        return updated, password

    async def reset_password(
        self, uow: ShiftsUnitOfWork, actor: Actor, employee_id: UUID, password: str | None = None
    ) -> str:
        require_admin(actor)
        employee = await self.get_employee(uow, actor, employee_id)
        if employee.idp_subject is None:
            raise NotFoundError("login")
        password = validate_password(password) if password is not None else new_password()
        await self._identity.set_password(employee.idp_subject, password)
        await self._audit(
            uow, actor, entity=e.AuditEntity.EMPLOYEE, entity_id=employee_id, diff={"password": {"to": "reset"}}
        )
        return password

    async def on_status_changed(self, uow: ShiftsUnitOfWork, employee_id: UUID, status: e.EmployeeStatus) -> None:
        employee = await uow.employees.get_by_id(employee_id)
        if employee is None or employee.idp_subject is None:
            return
        if status in (e.EmployeeStatus.DISMISSED, e.EmployeeStatus.SUSPENDED):
            await self._identity.set_enabled(employee.idp_subject, False)
        elif status is e.EmployeeStatus.ACTIVE:
            await self._identity.set_enabled(employee.idp_subject, True)

    # ------------------------------------------------------------ каналы

    async def issue_link_code(self, uow: ShiftsUnitOfWork, actor: Actor, kind: e.ChannelKind) -> m.ChannelLinkCode:
        if kind is e.ChannelKind.EMAIL:
            raise DomainValidationError("почта задаётся адресом, код привязки для мессенджеров")
        now = utc_now()
        for _ in range(LINK_CODE_ATTEMPTS):
            code = new_link_code()
            if await uow.link_codes.active_by_code(code, now) is None:
                break
        else:
            raise ServiceUnavailableError("не удалось выдать уникальный код привязки, повторите позже")
        return await uow.link_codes.create(
            dto.CreateChannelLinkCodeDTO(
                organization_id=actor.organization_id,
                employee_id=actor.employee_id,
                kind=kind,
                code=code,
                expires_at=now + timedelta(minutes=LINK_CODE_TTL_MINUTES),
            )
        )

    async def set_email(self, uow: ShiftsUnitOfWork, actor: Actor, address: str) -> m.EmployeeChannel:
        existing = await uow.channels.find_one(employee_id=actor.employee_id, kind=e.ChannelKind.EMAIL)
        async with unique_guard(uow, "address", "адрес уже привязан к другому сотруднику"):
            if existing is not None:
                updated = await uow.channels.update(
                    existing.id, dto.UpdateEmployeeChannelDTO(address=address, is_active=True)
                )
                assert updated is not None  # noqa: S101  # найден выше
                return updated
            return await uow.channels.create(
                dto.CreateEmployeeChannelDTO(
                    organization_id=actor.organization_id,
                    employee_id=actor.employee_id,
                    kind=e.ChannelKind.EMAIL,
                    address=address,
                )
            )

    async def remove_channel(self, uow: ShiftsUnitOfWork, actor: Actor, kind: e.ChannelKind) -> None:
        channel = await uow.channels.find_one(employee_id=actor.employee_id, kind=kind)
        if channel is None:
            raise NotFoundError("channel")
        await uow.channels.delete(channel.id)

    async def list_channels(self, uow: ShiftsUnitOfWork, actor: Actor) -> list[m.EmployeeChannel]:
        return await uow.channels.active_for(actor.employee_id)

    # ------------------------------------------------------------ команды

    async def create_team(self, uow: ShiftsUnitOfWork, actor: Actor, *, name: str, commander_id: UUID | None) -> m.Team:
        if actor.role is e.EmployeeRole.GUARD:
            raise DomainValidationError("команду создаёт командир или администратор")
        commander = commander_id or actor.employee_id
        commander_employee = await uow.employees.get_in_org(actor.organization_id, commander)
        if commander_employee is None:
            raise NotFoundError("employee")
        if commander_employee.role is e.EmployeeRole.GUARD:
            raise DomainValidationError("командиром может быть сотрудник с ролью commander, admin или owner")
        if actor.is_commander and commander != actor.employee_id:
            raise DomainValidationError("командир создаёт команду только на себя")
        async with unique_guard(uow, "name", "команда с таким именем есть"):
            team = await uow.teams.create(
                dto.CreateTeamDTO(
                    organization_id=actor.organization_id,
                    name=name,
                    commander_id=commander,
                    created_by=actor.employee_id,
                )
            )
        await self._audit(
            uow, actor, entity=e.AuditEntity.TEAM, entity_id=team.id, diff={"name": {"to": name}}, action="create"
        )
        return team

    async def update_team(self, uow: ShiftsUnitOfWork, actor: Actor, team_id: UUID, patch: dto.UpdateTeamDTO) -> m.Team:
        await require_team_scope(uow, actor, team_id)
        team = await uow.teams.get_by_id(team_id)
        if team is None:
            raise NotFoundError("team")
        if patch.commander_id is not None:
            if actor.is_commander:
                raise DomainValidationError("сменить командира может администратор")
            if await uow.employees.get_in_org(actor.organization_id, patch.commander_id) is None:
                raise NotFoundError("employee")
        async with unique_guard(uow, "name", "команда с таким именем есть"):
            updated = await uow.teams.update(team_id, patch)
        assert updated is not None  # noqa: S101  # найдена выше
        diff = {k: {"to": str(v)} for k, v in patch.model_dump(exclude_unset=True).items()}
        await self._audit(uow, actor, entity=e.AuditEntity.TEAM, entity_id=team_id, diff=diff)
        return updated

    async def list_teams(self, uow: ShiftsUnitOfWork, actor: Actor) -> list[m.Team]:
        teams = await uow.teams.list_by_org(actor.organization_id)
        if actor.is_admin:
            return teams
        if actor.is_commander:
            mine = set(await uow.teams.commanded_by(actor.employee_id))
            own_team = await uow.team_members.team_of(actor.employee_id)
            return [t for t in teams if t.id in mine or t.id == own_team]
        own = await uow.team_members.team_of(actor.employee_id)
        return [t for t in teams if t.id == own]

    async def add_member(self, uow: ShiftsUnitOfWork, actor: Actor, team_id: UUID, employee_id: UUID) -> m.TeamMember:
        await require_team_scope(uow, actor, team_id)
        if await uow.teams.get_by_id(team_id) is None:
            raise NotFoundError("team")
        if await uow.employees.get_in_org(actor.organization_id, employee_id) is None:
            raise NotFoundError("employee")
        if await uow.team_members.active_membership(employee_id) is not None:
            raise AlreadyExistsError("у сотрудника уже есть активная команда", details={"field": "team"})
        member = await uow.team_members.create(
            dto.CreateTeamMemberDTO(organization_id=actor.organization_id, team_id=team_id, employee_id=employee_id)
        )
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.TEAM_MEMBER,
            entity_id=member.id,
            diff={"employee_id": {"to": str(employee_id)}},
            action="create",
        )
        return member

    async def remove_member(self, uow: ShiftsUnitOfWork, actor: Actor, team_id: UUID, employee_id: UUID) -> None:
        """Выход из команды открывает будущие места сотрудника на ресурсах команды."""
        await require_team_scope(uow, actor, team_id)
        membership = await uow.team_members.active_membership(employee_id)
        if membership is None or membership.team_id != team_id:
            raise NotFoundError("team_member")
        now = utc_now()
        await uow.team_members.update(membership.id, dto.UpdateTeamMemberDTO(left_at=now))
        resource_ids = set(await uow.resources.ids_of_teams([team_id]))
        opened = await self._engine.open_future_seats(
            uow,
            employee_id=employee_id,
            reason_code=e.ReasonCode.TEAM_CHANGE,
            actor_id=actor.employee_id,
            now=now,
            resource_ids=resource_ids,
        )
        settings = await uow.settings.get_by_id(actor.organization_id)
        for seat, duty in opened:
            await self._outreach.open_search_if_due(uow, seat, duty, settings, now)  # type: ignore[arg-type]  # настройки есть
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.TEAM_MEMBER,
            entity_id=membership.id,
            diff={"left_at": {"to": now.isoformat()}},
        )

    async def set_team_resources(
        self, uow: ShiftsUnitOfWork, actor: Actor, team_id: UUID, resource_ids: list[UUID]
    ) -> list[m.Resource]:
        await require_team_scope(uow, actor, team_id)
        if await uow.teams.get_by_id(team_id) is None:
            raise NotFoundError("team")
        resources = await uow.resources.list_by_org(actor.organization_id)
        by_id = {r.id: r for r in resources}
        unknown = [rid for rid in resource_ids if rid not in by_id]
        if unknown:
            raise NotFoundError("resource")
        for resource in resources:
            target = (
                team_id if resource.id in resource_ids else (None if resource.team_id == team_id else resource.team_id)
            )
            if target != resource.team_id:
                await uow.resources.update(resource.id, dto.UpdateResourceDTO(team_id=target))
        await self._audit(
            uow,
            actor,
            entity=e.AuditEntity.TEAM,
            entity_id=team_id,
            diff={"resources": {"to": [str(r) for r in resource_ids]}},
        )
        return [by_id[rid] for rid in resource_ids]

    async def subordinates(self, uow: ShiftsUnitOfWork, actor: Actor) -> list[tuple[m.Team, m.TeamMember, m.Employee]]:
        """Состав команд командира (администратору — всех команд) с карточками сотрудников."""
        if actor.role is e.EmployeeRole.GUARD:
            raise ForbiddenError("подчинённые есть у командира и администратора")
        teams = await uow.teams.list_by_org(actor.organization_id)
        if not actor.is_admin:
            mine = set(await uow.teams.commanded_by(actor.employee_id))
            teams = [t for t in teams if t.id in mine]
        out: list[tuple[m.Team, m.TeamMember, m.Employee]] = []
        for team in teams:
            for member in await uow.team_members.members_of(team.id):
                if member.employee_id == actor.employee_id:
                    continue  # командир состоит в своей команде, но сам себе не подчинённый
                employee = await uow.employees.get_by_id(member.employee_id)
                assert employee is not None  # noqa: S101  # FK
                out.append((team, member, employee))
        return out

    async def team_members(self, uow: ShiftsUnitOfWork, actor: Actor, team_id: UUID) -> list[m.TeamMember]:
        if actor.role is e.EmployeeRole.GUARD and await uow.team_members.team_of(actor.employee_id) != team_id:
            raise NotFoundError("team")
        return await uow.team_members.members_of(team_id)
