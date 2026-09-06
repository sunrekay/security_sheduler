import { useMemo, useState } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, type EmployeeSummary, type Seat } from "../lib/api";
import { useCabinet, useOrgTz } from "../lib/cabinet";
import { addDaysKey, dayKey, monthKey, todayKey, type DayKey } from "../lib/tz";
import { ArrowLeft, ChevronRight, Users } from "../lib/icons";
import { dayLabel, hoursOf, initials, keyTitle, plural, timeHM } from "../lib/format";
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
  const summaries = useQueries({ // ADR 0022: метки нагрузки, отказов и проблем у каждого
    queries: (list.data ?? []).map((s) => ({ queryKey: ["summary", s.employee_id], queryFn: () => api.get<EmployeeSummary>(`/employees/${s.employee_id}/summary`) })),
  });
  const summaryOf = (id: string) => summaries[(list.data ?? []).findIndex((s) => s.employee_id === id)]?.data;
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
                  <SummaryBadges summary={summaryOf(s.employee_id)} />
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

/** Метки сводки в списке: нагрузка периода, отказы за 90 дней, открытые проблемы (ADR 0022). */
function SummaryBadges({ summary }: { summary?: EmployeeSummary }) {
  if (!summary) return null;
  const issues = summary.declined_open + summary.unconfirmed_soon;
  const loadTone = summary.load_percent === null ? "" : summary.load_percent >= 100 ? "bad" : summary.load_percent >= 85 ? "warn" : "ok";
  return (
    <div className="row badges">
      {summary.load_percent !== null && <span className={`pill ${loadTone}`}>{summary.load_percent} % нормы</span>}
      {summary.absences > 0 && <span className="pill warn">отказов: {summary.absences}</span>}
      {summary.no_shows > 0 && <span className="pill bad">неявок: {summary.no_shows}</span>}
      {issues > 0 && <span className="pill bad">проблем: {issues}</span>}
    </div>
  );
}

/** Сводка над календарём подчинённого: нагрузка полосой, ближайшее подтверждение, отказы, открытые проблемы. */
function SummaryCard({ summary, tz, seatLink }: { summary?: EmployeeSummary; tz: string; seatLink: (id: string) => string }) {
  if (!summary) return <Skeleton count={1} />;
  const load = summary.load_percent;
  const tone = load === null ? "" : load >= 100 ? "bad" : load >= 85 ? "warn" : "ok";
  return (
    <div className="card summary">
      <div className="between">
        <strong>Нагрузка периода</strong>
        <span className={`pill ${tone}`}>{load === null ? "норма не загружена" : `${load} % нормы`}</span>
      </div>
      <div className="load-bar" aria-hidden="true"><i className={tone} style={{ width: `${Math.min(load ?? 0, 100)}%` }} /></div>
      <div className="meta">{hoursOf(summary.paid_minutes)} ч из {summary.norm_minutes === null ? "—" : `${hoursOf(summary.norm_minutes)} ч`}{summary.extra_shifts ? ` · сверх графика: ${summary.extra_shifts}` : ""}</div>
      <div className="facts-grid">
        <div>
          <span className="meta">Ближайшее подтверждение</span>
          {summary.next_confirmation ? (
            <Link to={seatLink(summary.next_confirmation.seat_id)}>{dayLabel(summary.next_confirmation.starts_at, tz)}, {timeHM(summary.next_confirmation.starts_at, tz)} · до {timeHM(summary.next_confirmation.due_at, tz)} {dayLabel(summary.next_confirmation.due_at, tz).toLowerCase()}</Link>
          ) : <strong>нет</strong>}
        </div>
        <div>
          <span className="meta">Отказы за 90 дней</span>
          <strong>{summary.absences}{summary.absences_under_2h ? ` (${summary.absences_under_2h} меньше чем за 2 ч)` : ""}</strong>
          {summary.last_absence_at && <span className="meta"> · последний {dayLabel(summary.last_absence_at, tz).toLowerCase()}</span>}
        </div>
        <div>
          <span className="meta">Неявки за 90 дней</span>
          <strong className={summary.no_shows ? "bad" : ""}>{summary.no_shows}</strong>
        </div>
        <div>
          <span className="meta">Открытые проблемы</span>
          <strong className={summary.declined_open + summary.unconfirmed_soon ? "bad" : ""}>
            {summary.declined_open + summary.unconfirmed_soon === 0 ? "нет" : [summary.declined_open ? `свободных мест после отказа: ${summary.declined_open}` : "", summary.unconfirmed_soon ? `не подтверждено в ближайшие 48 ч: ${summary.unconfirmed_soon}` : ""].filter(Boolean).join(", ")}
          </strong>
        </div>
      </div>
    </div>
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
  const summary = useQuery({ queryKey: ["summary", employeeId], queryFn: () => api.get<EmployeeSummary>(`/employees/${employeeId}/summary`), enabled: Boolean(employeeId) });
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
      <ErrorText error={seats.error ?? summary.error} />
      <SummaryCard summary={summary.data} tz={tz} seatLink={seatLink} />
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
