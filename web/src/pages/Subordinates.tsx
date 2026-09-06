import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, type Seat } from "../lib/api";
import { useCabinet, useOrgTz } from "../lib/cabinet";
import { addDaysKey, dayKey, monthKey, todayKey, type DayKey } from "../lib/tz";
import { ArrowLeft, ChevronRight, Users } from "../lib/icons";
import { initials, keyTitle, plural } from "../lib/format";
import { MonthCalendar, describeSummary, monthGrid, summarize } from "../components/MonthCalendar";
import { ShiftCard } from "../components/ShiftCard";
import { EmptyState, Skeleton } from "../components/EmptyState";
import { ErrorText } from "../lib/ui";

export interface Subordinate {
  employee_id: string;
  full_name: string;
  phone: string | null;
  status: string;
  is_schedulable: boolean;
  team_id: string;
  team_name: string;
  joined_at: string;
}

const STATUS: Record<string, [string, string]> = {
  active: ["в строю", "ok"],
  on_leave: ["в отпуске", "warn"],
  suspended: ["отстранён", "bad"],
  dismissed: ["уволен", "bad"],
};

export default function Subordinates() {
  const { base } = useCabinet();
  const list = useQuery({ queryKey: ["subordinates"], queryFn: () => api.get<Subordinate[]>("/me/subordinates") });
  const byTeam = useMemo(() => {
    const map = new Map<string, Subordinate[]>();
    for (const s of list.data ?? []) map.set(s.team_name, [...(map.get(s.team_name) ?? []), s]);
    return [...map.entries()];
  }, [list.data]);
  return (
    <>
      <h1>Подчинённые</h1>
      <ErrorText error={list.error} />
      {list.isLoading && <Skeleton count={3} />}
      {list.data && list.data.length === 0 && <EmptyState icon="shield" title="В ваших командах пока никого" text="Состав команд задаёт администратор." />}
      {byTeam.map(([team, members]) => (
        <section key={team}>
          <h2><Users width={18} height={18} style={{ verticalAlign: "-3px" }} /> {team} · {members.length} {plural(members.length, ["человек", "человека", "человек"])}</h2>
          {members.map((s) => {
            const [label, tone] = STATUS[s.status] ?? [s.status, ""];
            return (
              <Link key={s.employee_id} to={`${base}/subordinates/${s.employee_id}`} className="card press" style={{ display: "flex", gap: 12, alignItems: "center", color: "inherit" }}>
                <div className="avatar">{initials(s.full_name)}</div>
                <div style={{ flex: 1 }}>
                  <div style={{ fontWeight: 700 }}>{s.full_name}</div>
                  <div className="meta">{s.phone ?? "телефон не указан"}{!s.is_schedulable ? " · вне графика" : ""}</div>
                </div>
                <span className={`pill ${tone}`}>{label}</span>
                <ChevronRight />
              </Link>
            );
          })}
        </section>
      ))}
    </>
  );
}

export function SubordinateSchedule() {
  const { employeeId } = useParams();
  const navigate = useNavigate();
  const { seatLink } = useCabinet();
  const tz = useOrgTz();
  const today = todayKey(tz);
  const [month, setMonth] = useState<DayKey>(monthKey(today));
  const [selected, setSelected] = useState<DayKey | null>(today);
  const grid = useMemo(() => monthGrid(month), [month]);
  const range = { from: grid.start, to: addDaysKey(grid.end, 1) };
  const people = useQuery({ queryKey: ["subordinates"], queryFn: () => api.get<Subordinate[]>("/me/subordinates") });
  const person = people.data?.find((s) => s.employee_id === employeeId);
  const seats = useQuery({
    queryKey: ["employee-seats", employeeId, range],
    queryFn: () => api.get<Seat[]>(`/employees/${employeeId}/seats?from=${range.from}&to=${range.to}`),
    enabled: Boolean(employeeId),
  });
  const summaries = useMemo(() => summarize(seats.data ?? [], dayKey), [seats.data]);
  const dayItems = useMemo(
    () => (seats.data ?? []).filter((s) => selected !== null && dayKey(s.duty.starts_at, s.duty.timezone) === selected).sort((a, b) => a.duty.starts_at.localeCompare(b.duty.starts_at)),
    [seats.data, selected],
  );
  const monthCount = (seats.data ?? []).filter((s) => monthKey(dayKey(s.duty.starts_at, s.duty.timezone)) === month && s.version.status !== "cancelled").length;
  return (
    <>
      <button className="ghost" style={{ paddingLeft: 0 }} onClick={() => navigate(-1)}><ArrowLeft /> Подчинённые</button>
      <div className="card" style={{ display: "flex", gap: 12, alignItems: "center" }}>
        <div className="avatar lg">{person ? initials(person.full_name) : "…"}</div>
        <div>
          <div style={{ fontWeight: 800, fontSize: 18 }}>{person?.full_name ?? "Сотрудник"}</div>
          <div className="meta">{person?.team_name}{person?.phone ? ` · ${person.phone}` : ""}</div>
          <div className="meta">{monthCount} {plural(monthCount, ["смена", "смены", "смен"])} в этом месяце</div>
        </div>
      </div>
      <ErrorText error={seats.error} />
      <MonthCalendar month={month} today={today} onMonthChange={setMonth} selected={selected} onSelect={setSelected} summaries={summaries} compact loading={seats.isLoading} />
      {selected && (
        <div className="between"><h2>{keyTitle(selected, today)}</h2><span className="meta">{describeSummary(summaries.get(selected))}</span></div>
      )}
      {seats.isLoading && <Skeleton count={2} />}
      {seats.data && dayItems.length === 0 && <EmptyState title="Смен нет" />}
      {dayItems.map((seat) => (
        <ShiftCard key={seat.seat_id} seat={seat} onClick={() => navigate(seatLink(seat.seat_id))} />
      ))}
    </>
  );
}
