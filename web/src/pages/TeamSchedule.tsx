import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, type ApiError, type Employee, type Me, type Seat } from "../lib/api";
import { useCabinet, useOrgTz } from "../lib/cabinet";
import { addDaysKey, dayKey, monthKey, todayKey, type DayKey } from "../lib/tz";
import { useToast } from "../lib/toast";
import { keyTitle } from "../lib/format";
import { ErrorText } from "../lib/ui";
import { ShiftCard } from "../components/ShiftCard";
import { MonthCalendar, describeSummary, monthGrid, summarize } from "../components/MonthCalendar";
import { ConfirmSheet } from "../components/ConfirmSheet";
import { DeclineSheet } from "../components/DeclineSheet";
import { EmptyState, Skeleton } from "../components/EmptyState";
import { BottomSheet } from "../lib/sheet";

type Pending = { kind: "no_show"; seat: Seat } | { kind: "cancel"; seat: Seat } | { kind: "absence"; seat: Seat } | { kind: "assign"; seat: Seat } | null;

export default function TeamSchedule({ me }: { me: Me }) {
  const { seatLink } = useCabinet();
  const toast = useToast();
  const queryClient = useQueryClient();
  const tz = useOrgTz();
  const today = todayKey(tz);
  const [month, setMonth] = useState<DayKey>(monthKey(today));
  const [selected, setSelected] = useState<DayKey | null>(today);
  const grid = useMemo(() => monthGrid(month), [month]);
  const range = { from: grid.start, to: addDaysKey(grid.end, 1) };
  const seats = useQuery({ queryKey: ["duties", range], queryFn: () => api.get<Seat[]>(`/duties?from=${range.from}&to=${range.to}`) });
  const staff = useQuery({
    queryKey: ["employees-all"],
    queryFn: () => api.get<{ items: Employee[] }>("/employees?limit=200"),
    enabled: me.role === "admin" || me.role === "owner",
  });
  const [pending, setPending] = useState<Pending>(null);
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["duties"] });
    queryClient.invalidateQueries({ queryKey: ["searches"] });
  };
  const fail = (e: ApiError) => { toast("bad", e.message); refresh(); };
  const done = (text: string) => () => { setPending(null); toast("ok", text); refresh(); };
  const absence = useMutation({
    mutationFn: ({ seat, reason, comment }: { seat: Seat; reason: string; comment: string }) =>
      api.post(`/seats/${seat.seat_id}/absence`, { base_version_no: seat.version.version_no, reason_code: reason, comment: comment || undefined }),
    onSuccess: done("Невыход записан, место открыто"),
    onError: fail,
  });
  const assign = useMutation({
    mutationFn: ({ seat, employeeId, comment }: { seat: Seat; employeeId: string; comment: string }) =>
      api.post(`/seats/${seat.seat_id}/assign`, { base_version_no: seat.version.version_no, employee_id: employeeId, comment: comment || undefined }),
    onSuccess: done("Сотрудник назначен"),
    onError: fail,
  });
  const attendance = useMutation({
    mutationFn: ({ seat, result, replacement }: { seat: Seat; result: "completed" | "no_show"; replacement: boolean }) =>
      api.post(`/seats/${seat.seat_id}/attendance`, { base_version_no: seat.version.version_no, result, search_replacement: replacement }),
    onSuccess: (_, v) => done(v.result === "completed" ? "Выход отмечен" : "Неявка записана, ищем замену на остаток")(),
    onError: fail,
  });
  const startSearch = useMutation({ mutationFn: (seat: Seat) => api.post(`/seats/${seat.seat_id}/search`), onSuccess: done("Поиск замены запущен"), onError: fail });
  const cancelDuty = useMutation({ mutationFn: (seat: Seat) => api.post(`/duties/${seat.duty.duty_id}/cancel`), onSuccess: done("Наряд отменён"), onError: fail });

  const summaries = useMemo(() => summarize(seats.data ?? [], dayKey), [seats.data]);
  const dayItems = useMemo(
    () => (seats.data ?? []).filter((s) => selected !== null && dayKey(s.duty.starts_at, s.duty.timezone) === selected).sort((a, b) => a.duty.starts_at.localeCompare(b.duty.starts_at) || a.position - b.position),
    [seats.data, selected],
  );
  const now = Date.now();
  const name = (id: string | null) => (id ? staff.data?.items.find((s) => s.employee_id === id)?.full_name ?? `сотрудник ${id.slice(0, 8)}` : null);
  return (
    <>
      <h1>Наряды</h1>
      <ErrorText error={seats.error} />
      <MonthCalendar month={month} today={today} onMonthChange={setMonth} selected={selected} onSelect={setSelected} summaries={summaries} loading={seats.isLoading} />
      {selected && (
        <div className="between"><h2>{keyTitle(selected, today)}</h2><span className="meta">{describeSummary(summaries.get(selected))}</span></div>
      )}
      {seats.isLoading && <Skeleton count={2} />}
      {seats.data && selected && dayItems.length === 0 && <EmptyState title="Нарядов нет" text="Наряды создаёт график; выберите другой день." />}
      {dayItems.map((seat) => {
        const st = seat.version.status;
        const occupied = st === "planned" || st === "confirmed";
        const started = new Date(seat.duty.starts_at).getTime() <= now;
        const vacant = st === "open" || st === "searching" || st === "escalated";
        return (
          <ShiftCard key={seat.seat_id} seat={seat}>
            <div className="grid" style={{ gridColumn: "1 / -1", gap: 6 }}>
              <div className="meta">{name(seat.version.employee_id) ?? "место свободно"}</div>
              <div className="row">
                {occupied && !started && <button className="secondary" onClick={() => setPending({ kind: "absence", seat })}>Невыход</button>}
                {occupied && started && (
                  <>
                    <button onClick={() => attendance.mutate({ seat, result: "completed", replacement: false })} disabled={attendance.isPending}>Вышел</button>
                    <button className="danger" onClick={() => setPending({ kind: "no_show", seat })}>Не вышел</button>
                  </>
                )}
                {vacant && <button onClick={() => setPending({ kind: "assign", seat })}>Назначить</button>}
                {st === "open" && <button className="secondary" onClick={() => startSearch.mutate(seat)} disabled={startSearch.isPending}>Искать замену</button>}
                {(me.role === "admin" || me.role === "owner") && seat.duty.status === "planned" && (
                  <button className="ghost" onClick={() => setPending({ kind: "cancel", seat })}>Отменить наряд</button>
                )}
                <Link to={seatLink(seat.seat_id)} className="btn ghost" style={{ padding: "8px 10px" }}>История</Link>
              </div>
            </div>
          </ShiftCard>
        );
      })}

      <DeclineSheet
        open={pending?.kind === "absence"}
        busy={absence.isPending}
        onClose={() => setPending(null)}
        onSubmit={(reason, comment) => pending?.kind === "absence" && absence.mutate({ seat: pending.seat, reason, comment })}
      />
      <ConfirmSheet
        open={pending?.kind === "no_show"}
        title="Сотрудник не вышел?"
        text="Место откроется на остаток смены, и мы начнём искать замену."
        confirmLabel="Да, не вышел — искать замену"
        danger
        busy={attendance.isPending}
        onClose={() => setPending(null)}
        onConfirm={() => pending?.kind === "no_show" && attendance.mutate({ seat: pending.seat, result: "no_show", replacement: true })}
      />
      <ConfirmSheet
        open={pending?.kind === "cancel"}
        title="Отменить наряд?"
        text="Все места наряда закроются, сотрудники получат уведомление."
        confirmLabel="Отменить наряд"
        danger
        busy={cancelDuty.isPending}
        onClose={() => setPending(null)}
        onConfirm={() => pending?.kind === "cancel" && cancelDuty.mutate(pending.seat)}
      />
      <AssignSheet
        open={pending?.kind === "assign"}
        staff={staff.data?.items}
        busy={assign.isPending}
        onClose={() => setPending(null)}
        onSubmit={(employeeId, comment) => pending?.kind === "assign" && assign.mutate({ seat: pending.seat, employeeId, comment })}
      />
    </>
  );
}

function AssignSheet({ open, staff, busy, onClose, onSubmit }: { open: boolean; staff?: Employee[]; busy?: boolean; onClose: () => void; onSubmit: (employeeId: string, comment: string) => void }) {
  const [employeeId, setEmployeeId] = useState("");
  const [comment, setComment] = useState("");
  const [query, setQuery] = useState("");
  const options = (staff ?? []).filter((s) => s.is_schedulable && s.status === "active" && s.full_name.toLowerCase().includes(query.toLowerCase()));
  return (
    <BottomSheet open={open} title="Назначить сотрудника" onClose={onClose}>
      {staff ? (
        <>
          <input placeholder="Поиск по имени" value={query} onChange={(e) => setQuery(e.target.value)} style={{ width: "100%", marginBottom: 8 }} />
          <div className="reasons" style={{ maxHeight: "40vh", overflowY: "auto" }}>
            {options.map((s) => (
              <button key={s.employee_id} type="button" className={s.employee_id === employeeId ? "active" : ""} onClick={() => setEmployeeId(s.employee_id)}>{s.full_name}</button>
            ))}
            {options.length === 0 && <p className="meta">Никого не найдено.</p>}
          </div>
        </>
      ) : (
        <label>Идентификатор сотрудника<input value={employeeId} onChange={(e) => setEmployeeId(e.target.value)} /></label>
      )}
      <label style={{ marginTop: 8 }}>Комментарий, если есть предупреждения правил<input value={comment} onChange={(e) => setComment(e.target.value)} /></label>
      <button className="lg block" style={{ marginTop: 12 }} disabled={!employeeId || busy} onClick={() => onSubmit(employeeId, comment)}>Назначить</button>
    </BottomSheet>
  );
}
