"""Задания cron. Перечень и расписание — docs/shifts/README.md. Каждое — разовый идемпотентный процесс."""

from __future__ import annotations

import asyncio
import csv
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import time as dtime, timedelta
from pathlib import Path
from uuid import UUID

from sched_services import utc_now
from sched_services.observability import log_fields
from sched_services.redis import lock_key
from src.composition import AppContainer
from src.constants import OUTBOX_MAX_ATTEMPTS
from src.db import dto, enums as e, models as m
from src.services.common import Actor
from src.services.events import Aggregate, EventType
from src.services.schedule import zone

log = logging.getLogger("shifts.cron")

LOCK_TTL_SECONDS = 600


async def _organizations(container: AppContainer) -> list[m.Organization]:
    async with container.uow(bypass_rls=True) as uow:
        return list(await uow.organizations.list_active())


async def _locked(
    container: AppContainer, job: str, organization_id: UUID | None, body: Callable[[], Awaitable[None]]
) -> str:
    key = lock_key(job, organization_id)
    token = await container.redis.lock.acquire(key, ttl_seconds=LOCK_TTL_SECONDS)
    if token is None:
        container.metrics.inc("shifts_cron_job_total", {"job": job, "outcome": "skipped_locked"})
        return "skipped_locked"
    try:
        await body()
    finally:
        await container.redis.lock.release(key, token)
    return "ok"


async def generate_duties(container: AppContainer) -> None:
    for organization in await _organizations(container):

        async def body(org: m.Organization = organization) -> None:
            today = utc_now().astimezone(zone(org.timezone)).date()
            async with container.uow(org.id) as uow:
                report = await container.staffing.generate_duties(uow, org.id, today)
            log.info(
                "duties generated",
                extra=log_fields(
                    event="generate_duties",
                    organization_id=str(org.id),
                    duties=report.duties_created,
                    seats=report.seats_created,
                    conflicts=len(report.conflicts),
                ),
            )

        await _locked(container, "generate_duties", organization.id, body)


async def search_horizon_check(container: AppContainer) -> None:
    for organization in await _organizations(container):
        async with container.uow(organization.id) as uow:
            await uow.outbox.add(
                EventType.SEARCH_HORIZON_CHECK,
                Aggregate.ORGANIZATION,
                organization.id,
                {"organization_id": str(organization.id)},
                organization_id=organization.id,
            )


async def auto_complete_attendance(container: AppContainer) -> None:
    for organization in await _organizations(container):

        async def body(org: m.Organization = organization) -> None:
            async with container.uow(org.id) as uow:
                count = await container.staffing.auto_complete(uow, org.id)
            log.info(
                "attendance auto-completed",
                extra=log_fields(event="auto_complete_attendance", organization_id=str(org.id), count=count),
            )

        await _locked(container, "auto_complete_attendance", organization.id, body)


async def recalc_workloads(container: AppContainer) -> None:
    now = utc_now()
    for organization in await _organizations(container):

        async def body(org: m.Organization = organization) -> None:
            async with container.uow(org.id) as uow:
                for employee in await uow.employees.schedulable_active(org.id):
                    await container.engine.recompute_workload(uow, employee.id, now)

        await _locked(container, "recalc_workloads", organization.id, body)


async def daily_digest(container: AppContainer) -> None:
    for organization in await _organizations(container):
        today = utc_now().astimezone(zone(organization.timezone)).date()
        async with container.uow(organization.id) as uow:
            await uow.outbox.add(
                EventType.DIGEST_DAILY,
                Aggregate.ORGANIZATION,
                organization.id,
                {"organization_id": str(organization.id), "digest_date": today.isoformat()},
                organization_id=organization.id,
            )


async def outbox_cleanup(container: AppContainer) -> None:
    threshold = utc_now() - timedelta(days=container.settings.outbox_retention_days)

    async def body() -> None:
        async with container.uow(bypass_rls=True) as uow:
            deleted = await uow.outbox.delete_processed_before(threshold)
        log.info("outbox cleaned", extra=log_fields(event="outbox_cleanup", deleted=deleted))

    await _locked(container, "outbox_cleanup", None, body)


async def outbox_redrive(container: AppContainer) -> None:
    async with container.uow(bypass_rls=True) as uow:
        count = await uow.outbox.redrive_dead(OUTBOX_MAX_ATTEMPTS)
    log.info("outbox redriven", extra=log_fields(event="outbox_redrive", count=count))


@dataclass(frozen=True)
class Credentials:
    """Логин и пароль, выданные заданием; печатает только entrypoint, в логи не попадают."""

    username: str
    password: str


DEMO_GUARD_NAMES = ("Иван Петров", "Сергей Смирнов", "Алексей Иванов", "Дмитрий Кузнецов", "Николай Попов")
DEMO_GUARDS = len(
    DEMO_GUARD_NAMES
)  # четверо закрывают пост по кругу 2/2, пятый — свободный кандидат (ADR 0016: с именами)


async def provision_organization(
    container: AppContainer,
    *,
    slug: str,
    name: str,
    timezone: str = "Europe/Moscow",
    owner_login: str | None = None,
    owner_name: str = "Владелец",
    owner_password: str | None = None,
) -> tuple[UUID, Credentials | None]:
    """Организация и, если задан owner_login, владелец с логином — первый вход в новую организацию."""
    async with container.uow(bypass_rls=True) as uow:
        organization = await container.tenancy.provision_organization(uow, slug=slug, name=name, timezone=timezone)
        if owner_login is None:
            return organization.id, None
        owner = await uow.employees.create(
            dto.CreateEmployeeDTO(
                organization_id=organization.id, full_name=owner_name, role=e.EmployeeRole.OWNER, is_schedulable=False
            )
        )
        actor = Actor(
            employee_id=owner.id, organization_id=organization.id, role=e.EmployeeRole.OWNER, is_schedulable=False
        )
        _, password = await container.tenancy.issue_login(uow, actor, owner.id, owner_login, owner_password)
        await container.tenancy.sync_organization_members(uow, organization)
        return organization.id, Credentials(f"{slug}.{owner_login}", password)


async def seed_demo(  # один сценарий стенда: роли, объект, график и наряды в одной транзакции
    container: AppContainer, *, slug: str, name: str, timezone: str = "Europe/Moscow", password: str | None = None
) -> list[Credentials]:
    """Демо-организация для стенда: роли с логинами, объект, пост с окнами D/N, график 2/2, наряды на горизонт.

    password — общий пароль всех демо-логинов (стенд пересоздаётся, а пароль остаётся известным); без него — случайные.
    """
    organization_id, owner = await provision_organization(
        container,
        slug=slug,
        name=name,
        timezone=timezone,
        owner_login="owner",
        owner_name="Олег Морозов",
        owner_password=password,
    )
    assert owner is not None  # noqa: S101  # owner_login задан
    credentials = [owner]
    tenancy, staffing = container.tenancy, container.staffing
    today = utc_now().astimezone(zone(timezone)).date()
    async with container.uow(organization_id) as uow:
        owner_employee = await uow.employees.find_one(login="owner")
        assert owner_employee is not None  # noqa: S101  # только что создан
        actor = Actor(
            employee_id=owner_employee.id,
            organization_id=organization_id,
            role=e.EmployeeRole.OWNER,
            is_schedulable=False,
        )

        async def hire(
            full_name: str, role: e.EmployeeRole, login: str, *, phone: str | None = None, schedulable: bool = True
        ) -> m.Employee:
            employee = await tenancy.create_employee(
                uow,
                actor,
                dto.CreateEmployeeDTO(
                    organization_id=organization_id,
                    full_name=full_name,
                    role=role,
                    phone=phone,
                    is_schedulable=schedulable,
                ),
            )
            _, issued = await tenancy.issue_login(uow, actor, employee.id, login, password)
            credentials.append(Credentials(f"{slug}.{login}", issued))
            return employee

        await hire("Анна Соколова", e.EmployeeRole.ADMIN, "admin", schedulable=False)
        commander = await hire("Пётр Волков", e.EmployeeRole.COMMANDER, "commander", phone="+79000000001")
        guards = [
            await hire(DEMO_GUARD_NAMES[i], e.EmployeeRole.GUARD, f"guard{i + 1}", phone=f"+7900100000{i}")
            for i in range(DEMO_GUARDS)
        ]
        site = await staffing.create_site(uow, actor, name=name, address="ул. Примерная, 1", timezone=None)
        team = await tenancy.create_team(uow, actor, name="Команда А", commander_id=commander.id)
        post = await staffing.create_resource(
            uow, actor, site_id=site.id, kind=e.ResourceKind.POST, name="Пост 1", headcount=1, team_id=team.id
        )
        await staffing.set_windows(
            uow,
            actor,
            post.id,
            [
                dto.CreateShiftWindowDTO(
                    organization_id=organization_id,
                    resource_id=post.id,
                    code=code,
                    starts_local=starts,
                    duration_minutes=720,
                    paid_minutes=660,
                )
                for code, starts in (("D", dtime(8, 0)), ("N", dtime(20, 0)))
            ],
        )
        for employee in (commander, *guards):
            await tenancy.add_member(uow, actor, team.id, employee.id)
            await staffing.grant_clearance(
                uow, actor, employee_id=employee.id, site_id=site.id, granted_at=today, expires_at=None
            )
        template = await staffing.create_template(uow, actor, name="2/2 день-ночь", cycle=["D", "N", "-", "-"])
        for offset, guard in enumerate(guards[:4]):  # сдвиг якоря на день: пост закрыт днём и ночью каждый день
            await staffing.create_assignment(
                uow,
                actor,
                employee_id=guard.id,
                template_id=template.id,
                resource_id=post.id,
                anchor_date=today - timedelta(days=offset),
                valid_from=today,
                valid_to=None,
            )
        report = await staffing.generate_duties(uow, organization_id, today)
        organization = await uow.organizations.get_by_id(organization_id)
        assert organization is not None  # noqa: S101  # создана выше
        await tenancy.sync_organization_members(uow, organization)
    log.info(
        "demo seeded",
        extra=log_fields(event="seed_demo", organization_id=str(organization_id), duties=report.duties_created),
    )
    return credentials


async def sync_organization_members(container: AppContainer) -> None:
    for organization in await _organizations(container):

        async def body(org: m.Organization = organization) -> None:
            async with container.uow(org.id) as uow:
                added = await container.tenancy.sync_organization_members(uow, org)
            log.info(
                "organization members synced",
                extra=log_fields(event="sync_organization_members", organization_id=str(org.id), added=added),
            )

        await _locked(container, "sync_organization_members", organization.id, body)


async def load_calendar_norms(container: AppContainer, *, path: str, country: str = "RU") -> int:
    """CSV: year,month,norm_minutes."""
    rows = 0
    content = await asyncio.to_thread(Path(path).read_text, encoding="utf-8")
    async with container.uow(bypass_rls=True) as uow:
        if True:
            for row in csv.DictReader(content.splitlines()):
                await uow.calendar_norms.upsert(
                    dto.CreateCalendarNormDTO(
                        country=country,
                        year=int(row["year"]),
                        month=int(row["month"]),
                        norm_minutes=int(row["norm_minutes"]),
                    )
                )
                rows += 1
    return rows


JOBS: dict[str, Callable[[AppContainer], Awaitable[None]]] = {
    "generate_duties": generate_duties,
    "search_horizon_check": search_horizon_check,
    "auto_complete_attendance": auto_complete_attendance,
    "recalc_workloads": recalc_workloads,
    "daily_digest": daily_digest,
    "outbox_cleanup": outbox_cleanup,
    "outbox_redrive": outbox_redrive,
    "sync_organization_members": sync_organization_members,
}


async def run_job(container: AppContainer, name: str) -> str:
    job = JOBS.get(name)
    if job is None:
        raise KeyError(name)
    started = time.perf_counter()
    try:
        await job(container)
    except Exception:
        container.metrics.inc("shifts_cron_job_total", {"job": name, "outcome": "error"})
        raise
    finally:
        container.metrics.observe("shifts_cron_job_duration_seconds", time.perf_counter() - started, {"job": name})
    container.metrics.inc("shifts_cron_job_total", {"job": name, "outcome": "ok"})
    return "ok"
