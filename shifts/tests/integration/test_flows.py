"""Сквозные потоки первой версии: невыход → поиск → доска → бронирование; подтверждение; неявка; отмена; эскалация."""

from datetime import timedelta
from uuid import uuid4

import pytest

from src.db import dto, enums as e
from src.exceptions import DomainValidationError, ForbiddenError, NotFoundError, SeatStateConflictError
from src.worker.processor import OutboxProcessor
from tests.conftest import FROZEN_NOW, World, days_ahead

pytestmark = pytest.mark.integration


async def drain(world: World) -> int:
    processor = OutboxProcessor(world.container)
    total = 0
    for _ in range(6):
        processed = await processor.run_once()
        total += processed
        if processed == 0:
            break
    return total


async def current_version_no(world: World, seat_id) -> int:
    async with world.uow() as uow:
        return (await uow.versions.history(seat_id))[-1].version_no


async def test_absence_opens_search_board_and_booking(world: World):
    _, seat = await world.duty(days_ahead(2), employee=world.guards[0])
    commander = world.actor(world.commander)
    async with world.uow() as uow:
        view, search = await world.container.staffing.report_absence(
            uow, commander, seat.id, base_version_no=1, reason_code=e.ReasonCode.FAMILY, comment="позвонил"
        )
        assert search is not None and search.stage is e.SearchStage.BOARD
        history = await uow.versions.history(seat.id)
        assert history[1].status is e.SeatStatus.OPEN and history[1].reason_code is e.ReasonCode.FAMILY
        assert view.version.status is e.SeatStatus.SEARCHING
        absences = await uow.absences.in_range(
            world.organization.id, FROZEN_NOW - timedelta(days=1), FROZEN_NOW + timedelta(days=1)
        )
        assert absences[0].reported_via is e.ReportedVia.COMMANDER and absences[0].lead_minutes > 0
    async with world.uow() as uow:  # ADR 0017: в списке поисков видно, кого заменяем
        listed = await world.container.outreach.list_searches(uow, commander, state=e.SearchState.ACTIVE, limit=10)
        assert listed[0].replaced_employee_name == world.guards[0].full_name and listed[0].site_name == world.site.name
    await drain(world)
    async with world.uow() as uow:
        candidates = await uow.candidates.for_search(search.id)
        ranked = [c for c in candidates if c.rank is not None]
        flags = [c.in_team for c in ranked]
        assert ranked and flags[0] is True and flags == sorted(flags, reverse=True)  # члены команды раньше остальных
        excluded = next(c for c in candidates if c.employee_id == world.guards[0].id)
        assert "F_REPLACED" in excluded.excluded_by and "F_OVERLAP" not in excluded.excluded_by  # ADR 0018
        assert world.commander.id not in {c.employee_id for c in candidates}  # ADR 0018: командира на выход не зовут
    async with world.uow() as uow:
        board = await world.container.staffing.board(
            uow, world.actor(world.guards[1]), start=FROZEN_NOW, end=FROZEN_NOW + timedelta(days=7)
        )
        assert [v.seat_id for v in board] == [seat.id] and board[0].version.employee_id is None
        empty = await world.container.staffing.board(
            uow, world.actor(world.guards[0]), start=FROZEN_NOW, end=FROZEN_NOW + timedelta(days=7)
        )
        assert empty == []
        with pytest.raises(ForbiddenError):
            await world.container.staffing.board(uow, world.actor(world.admin), start=FROZEN_NOW, end=FROZEN_NOW)
    version_no = await current_version_no(world, seat.id)
    async with world.uow() as uow:
        booked = await world.container.staffing.book(uow, world.actor(world.guards[1]), seat.id, version_no)
        assert booked.version.status is e.SeatStatus.PLANNED
        assert booked.replaced_employee_name == world.guards[0].full_name  # кого заменяет взявший место
        refreshed = await uow.searches.get_by_id(search.id)
        assert refreshed.state is e.SearchState.FILLED and refreshed.close_reason is e.CloseReason.BOOKED
    async with world.uow() as uow:  # ADR 0018: закрытый поиск знает, кто взял смену
        filled = await world.container.outreach.list_searches(uow, commander, state=e.SearchState.FILLED, limit=10)
        assert filled[0].assigned_employee_name == world.guards[1].full_name
        first = filled[0]  # ADR 0020: счётчики и итерация
        assert first.candidates_eligible + first.candidates_warned + first.candidates_excluded == first.candidates_total
        assert first.candidates_excluded >= 1 and first.iteration == 1 and first.seat_status is e.SeatStatus.PLANNED
        assert first.current_search_id is None
    await drain(world)
    async with world.uow() as uow:
        feed = await world.container.notifications.feed(uow, world.actor(world.guards[1]), unread_only=True, limit=50)
        assert e.NotificationKind.SEAT_ASSIGNED in {n.kind for n in feed}
        due = [row for row in await uow.outbox.get_all(limit=200) if row.event_type == "confirmation.due"]
        assert due and due[0].available_at > FROZEN_NOW
        with pytest.raises(DomainValidationError):
            await world.container.notifications.feed(uow, world.actor(world.guards[1]), unread_only=True, limit=0)

    async with world.uow() as uow:  # второй поиск по тому же месту: закрытый ведёт к текущему
        version_no = (await uow.versions.history(seat.id))[-1].version_no
        _, again = await world.container.staffing.decline(
            uow,
            world.actor(world.guards[1]),
            seat.id,
            base_version_no=version_no,
            reason_code=e.ReasonCode.SICK,
            comment=None,
        )
        assert again is not None
        listed_all = await world.container.outreach.list_searches(uow, commander, state=None, limit=10)
        by_id = {s.search_id: s for s in listed_all}
        assert by_id[again.id].iteration == 2 and by_id[search.id].iteration == 1
        assert by_id[search.id].current_search_id == again.id and by_id[search.id].seat_status is e.SeatStatus.SEARCHING
        assert by_id[again.id].current_search_id is None


async def test_confirmation_due_deadline_and_decline(world: World):
    _, seat = await world.duty(days_ahead(1), employee=world.guards[0])
    async with world.uow() as uow:
        version = (await uow.versions.history(seat.id))[-1]
        await world.container.outreach.on_confirmation_due(uow, seat.id, version.id, 1)
    async with world.uow() as uow:
        confirmations = await uow.confirmations.for_version(version.id)
        assert len(confirmations) == 1 and confirmations[0].channel is e.DeliveryChannel.INAPP
        feed = await world.container.notifications.feed(uow, world.actor(world.guards[0]), unread_only=True, limit=10)
        assert feed[0].kind is e.NotificationKind.CONFIRMATION and feed[0].status is e.NotificationStatus.DELIVERED
        await world.container.notifications.mark_read(uow, world.actor(world.guards[0]), feed[0].id)
        await world.container.notifications.mark_read(uow, world.actor(world.guards[0]), feed[0].id)
        with pytest.raises(NotFoundError):
            await world.container.notifications.mark_read(uow, world.actor(world.guards[1]), feed[0].id)
        await world.container.outreach.on_confirmation_due(uow, seat.id, version.id, 2)
        assert len(await uow.confirmations.for_version(version.id)) == 2
    async with world.uow() as uow:
        result, search = await world.container.staffing.decline(
            uow, world.actor(world.guards[0]), seat.id, base_version_no=1, reason_code=e.ReasonCode.SICK, comment=None
        )
        assert result.version.status is e.SeatStatus.SEARCHING and search is not None
        history = await uow.versions.history(seat.id)
        assert history[1].source is e.VersionSource.CONFIRMATION
        assert all(c.answer is e.ConfirmationAnswer.NO for c in await uow.confirmations.for_version(version.id))
    async with world.uow() as uow:
        await world.container.outreach.on_confirmation_due(
            uow, seat.id, version.id, 3
        )  # версия сменилась — молчит (I9)
        assert len(await uow.confirmations.for_version(version.id)) == 2
        with pytest.raises(ForbiddenError):
            await world.container.staffing.decline(
                uow,
                world.actor(world.guards[1]),
                seat.id,
                base_version_no=3,
                reason_code=e.ReasonCode.SICK,
                comment=None,
            )
        with pytest.raises(DomainValidationError):
            await world.container.staffing.report_absence(
                uow,
                world.actor(world.admin),
                seat.id,
                base_version_no=3,
                reason_code=e.ReasonCode.DISMISSED,
                comment=None,
            )


async def test_confirm_and_deadline_actions(world: World):
    _, seat = await world.duty(days_ahead(1), employee=world.guards[0])
    async with world.uow() as uow:
        view = await world.container.staffing.confirm(uow, world.actor(world.guards[0]), seat.id, 1)
        assert view.version.status is e.SeatStatus.CONFIRMED
        with pytest.raises(SeatStateConflictError):
            await world.container.staffing.confirm(uow, world.actor(world.guards[0]), seat.id, 2)
        with pytest.raises(ForbiddenError):
            await world.container.staffing.confirm(uow, world.actor(world.guards[1]), seat.id, 2)
    _, seat2 = await world.duty(days_ahead(2), employee=world.guards[1])
    async with world.uow() as uow:
        v2 = (await uow.versions.history(seat2.id))[-1]
        await world.container.outreach.on_confirmation_deadline(uow, seat2.id, v2.id)
        assert (await uow.seats.get_by_id(seat2.id)).current_status is e.SeatStatus.PLANNED
        feed = await world.container.notifications.feed(uow, world.actor(world.commander), unread_only=True, limit=10)
        assert any(n.kind is e.NotificationKind.UNCONFIRMED for n in feed)
        await uow.settings.update(
            world.organization.id, dto.UpdateOrganizationSettingsDTO(unconfirmed_action=e.UnconfirmedAction.OPEN_SEAT)
        )
    async with world.uow() as uow:
        await world.container.outreach.on_confirmation_deadline(uow, seat2.id, v2.id)
        assert (await uow.seats.get_by_id(seat2.id)).current_status is e.SeatStatus.SEARCHING
        absences = await uow.absences.in_range(
            world.organization.id, FROZEN_NOW - timedelta(days=1), FROZEN_NOW + timedelta(days=1)
        )
        assert any(a.reason_code is e.ReasonCode.NO_CONFIRMATION for a in absences)
        await world.container.outreach.on_confirmation_deadline(uow, seat2.id, v2.id)  # версия сменилась — молчит


async def test_cutoff_escalates_and_manual_assign_closes(world: World):
    _, seat = await world.duty(
        days_ahead(0), code="N", employee=world.guards[0]
    )  # 20:00 МСК = 17:00 UTC, cutoff 14:00 UTC
    commander = world.actor(world.commander)
    async with world.uow() as uow:
        _, search = await world.container.staffing.report_absence(
            uow, commander, seat.id, base_version_no=1, reason_code=e.ReasonCode.TRANSPORT, comment=None
        )
        assert search is not None and search.urgent is False
    await drain(world)
    async with world.uow() as uow:
        await world.container.outreach.on_search_cutoff(uow, search.id)
        assert (await uow.seats.get_by_id(seat.id)).current_status is e.SeatStatus.ESCALATED
        refreshed = await uow.searches.get_by_id(search.id)
        assert refreshed.state is e.SearchState.ESCALATED and refreshed.close_reason is e.CloseReason.CUTOFF
        await world.container.outreach.on_search_cutoff(uow, search.id)  # идемпотентно
    await drain(world)
    version_no = await current_version_no(world, seat.id)
    async with world.uow() as uow:
        feed = await world.container.notifications.feed(uow, commander, unread_only=True, limit=10)
        assert any(n.kind is e.NotificationKind.ESCALATION for n in feed)
        assert world.container.channels.email.sent == []  # type: ignore[union-attr]  # у командира нет почты
        view = await world.container.staffing.assign(
            uow, commander, seat.id, base_version_no=version_no, employee_id=world.guards[1].id, comment=None
        )
        assert view.version.status is e.SeatStatus.CONFIRMED  # до начала меньше lead
    async with world.uow() as uow:
        with pytest.raises(SeatStateConflictError):
            await world.container.outreach.start_search(uow, commander, seat.id)


async def test_attendance_no_show_with_remainder_replacement(world: World):
    _, seat = await world.duty(days_ahead(0), code="D", employee=world.guards[0])  # 05:00–17:00 UTC, сейчас 09:00 UTC
    commander = world.actor(world.commander)
    async with world.uow() as uow:
        view, replacement = await world.container.staffing.attendance(
            uow,
            commander,
            seat.id,
            base_version_no=1,
            result=e.AttendanceResult.NO_SHOW,
            search_replacement=True,
            comment="не вышел",
        )
        assert (
            replacement is not None
            and replacement.version.status is e.SeatStatus.SEARCHING
            and view.version.status is e.SeatStatus.SEARCHING
        )
        history = await uow.versions.history(seat.id)
        assert [v.status for v in history] == [
            e.SeatStatus.PLANNED,
            e.SeatStatus.NO_SHOW,
            e.SeatStatus.OPEN,
            e.SeatStatus.SEARCHING,
        ]
        assert history[2].effective_from == FROZEN_NOW and history[2].reason_code is e.ReasonCode.NO_SHOW_REPLACEMENT
        search = await uow.searches.active_for_seat(seat.id)
        assert (
            search is not None and search.urgent is True and search.cutoff_at > FROZEN_NOW
        )  # ADR 0020: поиск идёт до конца смены
    await drain(world)  # search.opened: срок в прошлом → поиск идёт до конца смены, командир предупреждён (ADR 0020)
    async with world.uow() as uow:
        assert (await uow.seats.get_by_id(seat.id)).current_status is e.SeatStatus.SEARCHING
        warned = await world.container.notifications.feed(uow, commander, unread_only=True, limit=50)
        assert any(
            n.kind is e.NotificationKind.ESCALATION and n.template_params.get("search_active") == "yes" for n in warned
        )
        board = await world.container.staffing.board(
            uow, world.actor(world.guards[1]), start=FROZEN_NOW - timedelta(days=1), end=FROZEN_NOW + timedelta(days=1)
        )
        assert [v.seat_id for v in board] == [seat.id]
    version_no = await current_version_no(world, seat.id)
    async with world.uow() as uow:
        booked = await world.container.staffing.book(uow, world.actor(world.guards[1]), seat.id, version_no)
        assert booked.version.status is e.SeatStatus.CONFIRMED


async def test_attendance_rules_and_completed(world: World):
    _, future = await world.duty(days_ahead(2), employee=world.guards[0])
    _, past = await world.duty(days_ahead(0), code="D", employee=world.guards[1])
    commander = world.actor(world.commander)
    async with world.uow() as uow:
        with pytest.raises(SeatStateConflictError, match="не раньше"):
            await world.container.staffing.attendance(
                uow,
                commander,
                future.id,
                base_version_no=1,
                result=e.AttendanceResult.COMPLETED,
                search_replacement=False,
                comment=None,
            )
        view, replacement = await world.container.staffing.attendance(
            uow,
            commander,
            past.id,
            base_version_no=1,
            result=e.AttendanceResult.COMPLETED,
            search_replacement=False,
            comment=None,
        )
        assert view.version.status is e.SeatStatus.COMPLETED and replacement is None
        with pytest.raises(SeatStateConflictError):
            await world.container.staffing.attendance(
                uow,
                commander,
                past.id,
                base_version_no=2,
                result=e.AttendanceResult.NO_SHOW,
                search_replacement=False,
                comment=None,
            )
    _, late = await world.duty(days_ahead(0), code="N", employee=world.guards[2])
    async with world.uow() as uow:
        with pytest.raises(SeatStateConflictError):
            await world.container.staffing.attendance(
                uow,
                commander,
                late.id,
                base_version_no=1,
                result=e.AttendanceResult.COMPLETED,
                search_replacement=False,
                comment=None,
            )


async def test_cancel_duty_cancels_seats_and_search(world: World):
    duty, seat = await world.duty(days_ahead(3), employee=world.guards[0])
    commander, admin = world.actor(world.commander), world.actor(world.admin)
    async with world.uow() as uow:
        _, search = await world.container.staffing.report_absence(
            uow, commander, seat.id, base_version_no=1, reason_code=e.ReasonCode.OTHER, comment=None
        )
        assert search is not None  # до начала 68 ч — внутри горизонта 72 ч
    async with world.uow() as uow:
        with pytest.raises(ForbiddenError):
            await world.container.staffing.cancel_duty(uow, commander, duty.id)
        cancelled = await world.container.staffing.cancel_duty(uow, admin, duty.id)
        assert cancelled.status is e.DutyStatus.CANCELLED
        current = await uow.seats.get_by_id(seat.id)
        assert current.current_status is e.SeatStatus.CANCELLED and current.current_employee_id is None
        searches = await uow.searches.list_by_org(world.organization.id, state=None, limit=10)
        assert all(s.state is not e.SearchState.ACTIVE for s in searches)
        with pytest.raises(SeatStateConflictError):
            await world.container.staffing.cancel_duty(uow, admin, duty.id)
        with pytest.raises(NotFoundError):
            await world.container.staffing.cancel_duty(uow, admin, uuid4())
    await drain(world)


async def test_search_start_stop_and_listing(world: World):
    _, seat = await world.duty(days_ahead(5))
    commander = world.actor(world.commander)
    async with world.uow() as uow:
        assert await uow.searches.active_for_seat(seat.id) is None
        search = await world.container.outreach.start_search(uow, commander, seat.id)
        assert search.stage is e.SearchStage.BOARD
        with pytest.raises(SeatStateConflictError):
            await world.container.outreach.start_search(uow, commander, seat.id)
    async with world.uow() as uow:
        listed = await world.container.outreach.list_searches(uow, commander, state=e.SearchState.ACTIVE, limit=10)
        assert [s.search_id for s in listed] == [search.id]
        summary = listed[0]  # ADR 0017: сводка места без запроса на строку
        assert summary.site_name == world.site.name and summary.resource_name == world.resource.name
        assert (
            summary.replaced_employee_name is None and summary.candidates_total == 0
        )  # пост без сотрудника; кандидатов подберёт воркер
        detail = await world.container.outreach.get_search(uow, commander, search.id)
        assert detail.search.search_id == search.id and detail.offers == []
        assert all(detail.names[c.employee_id] for c in detail.candidates)  # ADR 0016: имена кандидатов
        stopped = await world.container.outreach.stop_search(uow, commander, search.id)
        assert stopped.state is e.SearchState.CANCELLED and stopped.close_reason is e.CloseReason.STOPPED
        assert (await uow.seats.get_by_id(seat.id)).current_status is e.SeatStatus.OPEN
        with pytest.raises(SeatStateConflictError):
            await world.container.outreach.stop_search(uow, commander, search.id)
        with pytest.raises(NotFoundError):
            await world.container.outreach.stop_search(uow, commander, uuid4())
        with pytest.raises(NotFoundError):
            await world.container.outreach.get_search(uow, commander, uuid4())
        with pytest.raises(DomainValidationError):
            await world.container.outreach.list_searches(uow, commander, state=None, limit=0)
        assert await world.container.outreach.list_searches(uow, world.actor(world.admin), state=None, limit=5)
    await drain(world)
    async with world.uow() as uow:
        assert (
            await world.container.outreach.on_horizon_check(uow, world.organization.id) == 0
        )  # 5 дней > горизонт 72 ч


async def test_horizon_check_opens_due_seats(world: World):
    _, seat = await world.duty(days_ahead(2))
    async with world.uow() as uow:
        assert await world.container.outreach.on_horizon_check(uow, world.organization.id) == 1
        assert (await uow.seats.get_by_id(seat.id)).current_status is e.SeatStatus.SEARCHING
        assert await world.container.outreach.on_horizon_check(uow, world.organization.id) == 0
