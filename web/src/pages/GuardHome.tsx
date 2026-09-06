import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, type ApiError, type Me, type Seat } from "../lib/api";
import { useCabinet, useOrgTz } from "../lib/cabinet";
import { useToast } from "../lib/toast";
import { keyLabel, durationMinutes, hoursOf, isNight, nightMinutes, monthName, timeHM } from "../lib/format";
import { addDaysKey, dayKey, monthKey, todayKey, type DayKey } from "../lib/tz";
import { HeroShift } from "../components/HeroShift";
import { ShiftCard } from "../components/ShiftCard";
import { WeekStrip, type DayDot, type WeekDay } from "../components/WeekStrip";
import { StatTiles } from "../components/StatTiles";
import { DeclineSheet } from "../components/DeclineSheet";
import { EmptyState, Skeleton } from "../components/EmptyState";
import { MonthCalendar, monthGrid, summarizeMine } from "../components/MonthCalendar";
import { REASON_TEXT } from "../components/labels";

const ACTIVE = new Set(["planned", "confirmed"]);
const COUNTED = new Set(["planned", "confirmed", "completed"]);
/** ADR 0015: свой отказ — место без сотрудника с записью absence; пока оно свободно, можно вернуться. */
const declinedOf = (s: Seat) => s.absence !== null && s.version.employee_id === null;
const SEAT_NOTE: Record<string, string> = { open: "Место пока свободно", searching: "Место свободно, идёт поиск замены", escalated: "Место свободно, передано командиру" };

export default function GuardHome({ me }: { me: Me }) {
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const { seatLink, base } = useCabinet();
  const tz = useOrgTz();
  const today = todayKey(tz);
  const thisMonth = monthKey(today);
  const [view, setView] = useState<"week" | "month">("week");
  const [month, setMonth] = useState<DayKey>(thisMonth);
  const [selected, setSelected] = useState<DayKey | null>(null);
  const [declining, setDeclining] = useState<Seat | null>(null);
  const grid = useMemo(() => monthGrid(month), [month]);
  const from = grid.start < thisMonth ? grid.start : thisMonth;
  const horizon = addDaysKey(today, 28);
  const to = grid.end > horizon ? addDaysKey(grid.end, 1) : horizon;
  const range = { from, to };
  const seats = useQuery({ queryKey: ["my-seats", range], queryFn: () => api.get<Seat[]>(`/seats/mine?from=${range.from}&to=${range.to}`) });
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["my-seats"] });
    queryClient.invalidateQueries({ queryKey: ["board"] });
    queryClient.invalidateQueries({ queryKey: ["feed"] });
  };
  const confirm = useMutation({
    mutationFn: (seat: Seat) => api.post(`/seats/${seat.seat_id}/confirm`, { base_version_no: seat.version.version_no }),
    onSuccess: () => { toast("ok", "Смена подтверждена. Ждём вас!"); refresh(); },
    onError: (e: ApiError) => { toast("bad", e.message); refresh(); },
  });
  const decline = useMutation({
    mutationFn: ({ seat, reason, comment }: { seat: Seat; reason: string; comment: string }) =>
      api.post(`/seats/${seat.seat_id}/decline`, { base_version_no: seat.version.version_no, reason_code: reason, comment: comment || undefined }),
    onSuccess: () => { setDeclining(null); toast("info", "Командир предупреждён, ищем замену. Передумаете — вернуться можно, пока место свободно"); refresh(); },
    onError: (e: ApiError) => { toast("bad", e.message); refresh(); },
  });
  const comeBack = useMutation({ // возврат после отказа — обычное бронирование текущей версии (ADR 0015)
    mutationFn: (seat: Seat) => api.post(`/seats/${seat.seat_id}/book`, { base_version_no: seat.version.version_no }),
    onSuccess: () => { toast("ok", "Вы снова на смене"); refresh(); },
    onError: (e: ApiError) => { toast("bad", e.code === "SEAT_TAKEN" ? "Место уже занял другой" : e.message); refresh(); },
  });

  const mine = useMemo(() => (seats.data ?? []).filter((s) => s.version.employee_id === me.employee_id || declinedOf(s)), [seats.data, me.employee_id]);
  const now = Date.now();
  const dayOf = (s: Seat) => dayKey(s.duty.starts_at, s.duty.timezone);
  const byStart = (a: Seat, b: Seat) => a.duty.starts_at.localeCompare(b.duty.starts_at);
  const upcoming = useMemo(
    () => mine.filter((s) => ACTIVE.has(s.version.status) && new Date(s.duty.ends_at).getTime() > now).sort(byStart),
    [mine, now],
  );
  const declinedAhead = useMemo(() => mine.filter((s) => declinedOf(s) && new Date(s.duty.starts_at).getTime() > now).sort(byStart), [mine, now]);
  const next = upcoming[0];
  const stats = useMemo(() => {
    const inMonth = mine.filter((s) => COUNTED.has(s.version.status) && monthKey(dayOf(s)) === thisMonth);
    const minutes = inMonth.reduce((acc, s) => acc + durationMinutes(s.duty.starts_at, s.duty.ends_at), 0);
    const night = inMonth.reduce((acc, s) => acc + nightMinutes(s.duty.starts_at, s.duty.ends_at, s.duty.timezone), 0);
    return { shifts: inMonth.length, hours: Math.round(minutes / 60), nightHours: Math.round(night / 60) };
  }, [mine, thisMonth]);
  const week: WeekDay[] = useMemo(
    () =>
      Array.from({ length: 7 }, (_, i) => {
        const key = addDaysKey(today, i);
        const dots = upcoming.filter((s) => dayOf(s) === key).map((s): DayDot => (isNight(s.duty.starts_at, s.duty.timezone) ? "night" : "shift"));
        const declined = declinedAhead.filter((s) => dayOf(s) === key).map((): DayDot => "declined");
        return { key, dots: [...dots, ...declined] };
      }),
    [today, upcoming, declinedAhead],
  );
  const listed = useMemo(() => {
    if (selected) return mine.filter((s) => dayOf(s) === selected && s.version.status !== "cancelled").sort(byStart);
    return [...upcoming.filter((s) => s !== next), ...declinedAhead].sort(byStart);
  }, [mine, upcoming, declinedAhead, next, selected]);
  const groups = useMemo(() => {
    const map = new Map<string, Seat[]>();
    for (const s of listed) {
      const label = keyLabel(dayOf(s), today);
      map.set(label, [...(map.get(label) ?? []), s]);
    }
    return [...map.entries()];
  }, [listed, today]);
  const completed = mine.filter((s) => s.version.status === "completed");
  const mineByDay = useMemo(() => summarizeMine(mine, dayKey, me.employee_id), [mine, me.employee_id]);

  return (
    <>
      <h1 style={{ marginBottom: 2 }}>Привет, {me.full_name}</h1>
      <p className="meta" style={{ marginTop: 0 }}>{[me.login, me.organization_name].filter(Boolean).join(" · ")}</p>
      {seats.isLoading && <Skeleton count={3} />}
      {next && (
        <HeroShift seat={next} busy={confirm.isPending || decline.isPending} onConfirm={() => confirm.mutate(next)} onDecline={() => setDeclining(next)} />
      )}
      {!seats.isLoading && !next && (
        <EmptyState
          icon="shield"
          title="Смен впереди нет"
          text="Внеплановые смены коллег можно взять в одно касание."
          action={<button onClick={() => navigate(`${base}/replacements`)}>Открыть замены</button>}
        />
      )}
      <div className="between" style={{ marginBottom: 8 }}>
        <h2 style={{ margin: 0 }}>{view === "week" ? "Ближайшая неделя" : "Календарь"}</h2>
        <div className="segment view-toggle" role="tablist">
          <button type="button" role="tab" aria-selected={view === "week"} className={view === "week" ? "active" : ""} onClick={() => setView("week")}>Неделя</button>
          <button type="button" role="tab" aria-selected={view === "month"} className={view === "month" ? "active" : ""} onClick={() => setView("month")}>Месяц</button>
        </div>
      </div>
      {view === "week" ? (
        <WeekStrip days={week} today={today} selected={selected} onSelect={setSelected} />
      ) : (
        <MonthCalendar month={month} today={today} onMonthChange={setMonth} selected={selected} onSelect={(d) => setSelected(selected === d ? null : d)} mine={mineByDay} compact loading={seats.isLoading} />
      )}
      {selected && groups.length === 0 && <EmptyState title="В этот день смен нет" />}
      {next && !selected && groups.length > 0 && <h2 className="section">Остальные смены</h2>}
      {groups.map(([label, items]) => (
        <section key={label}>
          <h2>{label}</h2>
          {items.map((seat) => {
            const future = new Date(seat.duty.starts_at).getTime() > now;
            return (
              <ShiftCard key={seat.seat_id} seat={seat} onClick={() => navigate(seatLink(seat.seat_id))}>
                {declinedOf(seat) && seat.absence && (
                  <p className="meta declined-note">
                    Вы отказались: {REASON_TEXT[seat.absence.reason_code] ?? seat.absence.reason_code}.{" "}
                    {future
                      ? `${SEAT_NOTE[seat.version.status] ?? "Место свободно"}; вернуться можно до ${timeHM(seat.duty.starts_at, seat.duty.timezone)} (${keyLabel(dayOf(seat), today).toLowerCase()}).`
                      : "Смена уже началась."}
                  </p>
                )}
                {declinedOf(seat) && future && (
                  <button onClick={(e) => { e.stopPropagation(); comeBack.mutate(seat); }} disabled={comeBack.isPending}>Вернуться на смену</button>
                )}
                {seat.version.status === "planned" && (
                  <button onClick={(e) => { e.stopPropagation(); confirm.mutate(seat); }} disabled={confirm.isPending}>Выйду</button>
                )}
                {ACTIVE.has(seat.version.status) && future && (
                  <button className="secondary" onClick={(e) => { e.stopPropagation(); setDeclining(seat); }} disabled={decline.isPending}>Не смогу</button>
                )}
              </ShiftCard>
            );
          })}
        </section>
      ))}
      {!selected && seats.data && <StatTiles month={monthName(thisMonth)} shifts={stats.shifts} hours={stats.hours} nightHours={stats.nightHours} />}
      {seats.data && completed.length > 0 && (
        <p className="meta">Отработано в этом месяце: {completed.length} смен, {hoursOf(completed.reduce((a, s) => a + durationMinutes(s.duty.starts_at, s.duty.ends_at), 0))} ч.</p>
      )}
      <DeclineSheet open={declining !== null} busy={decline.isPending} onClose={() => setDeclining(null)} onSubmit={(reason, comment) => declining && decline.mutate({ seat: declining, reason, comment })} />
    </>
  );
}
