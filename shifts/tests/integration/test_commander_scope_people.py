"""ADR 0021: область командира — посты его команд и места его подчинённых; повторный поиск из эскалации."""

from datetime import timedelta

import pytest

from src.db import dto, enums as e
from src.exceptions import ForbiddenError
from tests.conftest import FROZEN_NOW, World, days_ahead
from tests.integration.test_gaps import other_commander

pytestmark = pytest.mark.integration

WEEK = {"start": FROZEN_NOW, "end": FROZEN_NOW + timedelta(days=7)}


async def post_without_team(world: World):
    admin = world.actor(world.admin)
    async with world.uow() as uow:
        post = await world.container.staffing.create_resource(
            uow,
            admin,
            site_id=world.site.id,
            kind=e.ResourceKind.POST,
            name="Пост без команды",
            headcount=1,
            team_id=None,
        )
        await world.container.staffing.set_windows(
            uow,
            admin,
            post.id,
            [
                dto.CreateShiftWindowDTO(
                    organization_id=world.organization.id,
                    resource_id=post.id,
                    code="D",
                    starts_local=world.windows["D"].starts_local,
                    duration_minutes=world.windows["D"].duration_minutes,
                    paid_minutes=world.windows["D"].paid_minutes,
                )
            ],
        )
    return post


async def test_commander_sees_and_manages_subordinate_seat_on_foreign_post(world: World):
    post = await post_without_team(world)
    _, seat = await world.duty(days_ahead(2), employee=world.guards[0], resource=post)
    commander = world.actor(world.commander)
    stranger = await other_commander(world)
    async with world.uow() as uow:
        listed = await world.container.staffing.list_duty_seats(uow, commander, team_id=None, site_id=None, **WEEK)
        assert seat.id in {v.seat_id for v in listed}  # пост чужой, человек свой
        by_team = await world.container.staffing.list_duty_seats(
            uow, commander, team_id=world.team.id, site_id=None, **WEEK
        )
        assert seat.id not in {v.seat_id for v in by_team}  # фильтр по команде — только её посты
        assert seat.id not in {
            v.seat_id
            for v in await world.container.staffing.list_duty_seats(uow, stranger, team_id=None, site_id=None, **WEEK)
        }
        view, history = await world.container.staffing.get_seat(uow, commander, seat.id)
        assert view.seat_id == seat.id and history
        with pytest.raises(ForbiddenError):
            await world.container.staffing.get_seat(uow, stranger, seat.id)
    async with world.uow() as uow:  # невыход своего человека на чужом посту — в области; место остаётся видимым
        _, search = await world.container.staffing.report_absence(
            uow, commander, seat.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
        )
        assert search is not None
    async with world.uow() as uow:
        listed = await world.container.staffing.list_duty_seats(uow, commander, team_id=None, site_id=None, **WEEK)
        assert seat.id in {v.seat_id for v in listed}
        searches = await world.container.outreach.list_searches(uow, commander, state=None, limit=10)
        assert search.id in {s.search_id for s in searches}
        assert await world.container.outreach.list_searches(uow, stranger, state=None, limit=10) == []
        with pytest.raises(ForbiddenError):  # свободное место чужого человека — вне области чужого командира
            await world.container.staffing.get_seat(uow, stranger, seat.id)
        version_no = (await uow.versions.history(seat.id))[-1].version_no
        assigned = await world.container.staffing.assign(
            uow, commander, seat.id, base_version_no=version_no, employee_id=world.guards[1].id, comment=None
        )
        assert assigned.version.employee_id == world.guards[1].id


async def test_restart_search_from_escalation(world: World):
    _, seat = await world.duty(days_ahead(0), code="N", employee=world.guards[0])
    commander = world.actor(world.commander)
    async with world.uow() as uow:
        _, first = await world.container.staffing.report_absence(
            uow, commander, seat.id, base_version_no=1, reason_code=e.ReasonCode.TRANSPORT, comment=None
        )
        assert first is not None
        await world.container.outreach.on_search_cutoff(uow, first.id)
        assert (await uow.seats.get_by_id(seat.id)).current_status is e.SeatStatus.ESCALATED
    async with world.uow() as uow:
        again = await world.container.outreach.start_search(uow, commander, seat.id)
        refreshed = await uow.seats.get_by_id(seat.id)
        assert refreshed.current_status is e.SeatStatus.SEARCHING and again.id != first.id
        assert again.state is e.SearchState.ACTIVE
        last = (await uow.versions.history(seat.id))[-1]
        assert last.source is e.VersionSource.MANUAL and last.actor_employee_id == commander.employee_id
        by_id = {
            s.search_id: s for s in await world.container.outreach.list_searches(uow, commander, state=None, limit=10)
        }
        assert by_id[first.id].iteration == 1 and by_id[again.id].iteration == 2
        assert by_id[first.id].state is e.SearchState.ESCALATED and by_id[again.id].state is e.SearchState.ACTIVE
