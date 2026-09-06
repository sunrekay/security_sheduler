import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, type ApiError, type Employee, type Me, type Seat } from "../lib/api";
import { useCabinet, useOrgTz } from "../lib/cabinet";
import { addDaysKey, dayKey, monthKey, todayKey, type DayKey } from "../lib/tz";
import { useToast } from "../lib/toast";
import { keyTitle, plural, span } from "../lib/format";
import { ErrorText } from "../lib/ui";
import { ShiftCard } from "../components/ShiftCard";
import { MonthCalendar, describeSummary, monthGrid, summarize } from "../components/MonthCalendar";
import { ConfirmSheet } from "../components/ConfirmSheet";
import { DeclineSheet } from "../components/DeclineSheet";
import { EmptyState, Skeleton } from "../components/EmptyState";
import type { Subordinate } from "./Subordinates";
import { AssignSheet, type Person } from "../components/AssignSheet";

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
  const manages = me.role === "admin" || me.role === "owner";
  const staff = useQuery({
    queryKey: ["assignable", me.role],
    queryFn: async (): Promise<Person[]> =>
      manages ? (await api.get<{ items: Employee[] }>("/employees?limit=200")).items : api.get<Subordinate[]>("/me/subordinates"),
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
  const duties = useMemo(() => { // наряд — заголовок, под ним места с людьми (ADR 0016)
    const map = new Map<string, Seat[]>();
    for (const s of dayItems) map.set(s.duty.duty_id, [...(map.get(s.duty.duty_id) ?? []), s]);
    return [...map.values()];
  }, [dayItems]);
  const now = Date.now();
  return (
    <>
      <h1 style={{ marginBottom: manages ? undefined : 4 }}>{manages ? "Наряды" : "Наряды команды"}</h1>
      {!manages && <p className="meta">Посты команд, которыми вы командуете: люди по местам и действия по каждому.</p>}
      <ErrorText error={seats.error} />
      <MonthCalendar month={month} today={today} onMonthChange={setMonth} selected={selected} onSelect={setSelected} summaries={summaries} loading={seats.isLoading} />
      {selected && (
        <div className="between"><h2>{keyTitle(selected, today)}</h2><span className="meta">{describeSummary(summaries.get(selected))}</span></div>
      )}
      {seats.isLoading && <Skeleton count={2} />}
      {seats.data && selected && dayItems.length === 0 && <EmptyState title="Нарядов нет" text="Наряды создаёт график; выберите другой день." />}
      {duties.map((group) => {
        const duty = group[0].duty;
        return (
          <section key={duty.duty_id} className="duty">
            <div className="between duty-head">
              <strong>{duty.site_name} · {duty.resource_name}</strong>
              <span className="meta">{span(duty.starts_at, duty.ends_at, duty.timezone)} · {group.length} {plural(group.length, ["место", "места", "мест"])}</span>
            </div>
            {group.map((seat) => {
              const st = seat.version.status;
              const occupied = st === "planned" || st === "confirmed";
              const started = new Date(seat.duty.starts_at).getTime() <= now;
              const vacant = st === "open" || st === "searching" || st === "escalated";
              const person = seat.version.employee_id ? seat.version.employee_name ?? "сотрудник" : null;
              return (
                <ShiftCard key={seat.seat_id} seat={seat}>
                  <div className="grid" style={{ gridColumn: "1 / -1", gap: 6 }}>
                    {person ? (
                      <div className="person">{person}{seat.replaced_employee_name ? <span className="meta"> · вместо: {seat.replaced_employee_name}</span> : null}</div>
                    ) : (
                      <div className="meta">место свободно{seat.replaced_employee_name ? ` · заменяем: ${seat.replaced_employee_name}` : ""}</div>
                    )}
                    <div className="row">
                      {occupied && !started && <button className="secondary" onClick={() => setPending({ kind: "absence", seat })}>Невыход</button>}
                      {occupied && started && (
                        <>
                          <button onClick={() => attendance.mutate({ seat, result: "completed", replacement: false })} disabled={attendance.isPending}>Вышел</button>
                          <button className="danger" onClick={() => setPending({ kind: "no_show", seat })}>Не вышел</button>
                        </>
                      )}
                      {vacant && <button onClick={() => setPending({ kind: "assign", seat })}>Назначить</button>}
                      {(st === "open" || st === "escalated") && <button className="secondary" onClick={() => startSearch.mutate(seat)} disabled={startSearch.isPending}>{st === "escalated" ? "Искать снова" : "Искать замену"}</button>}
                      {manages && seat.duty.status === "planned" && (
                        <button className="ghost" onClick={() => setPending({ kind: "cancel", seat })}>Отменить наряд</button>
                      )}
                      <Link to={seatLink(seat.seat_id)} className="btn ghost" style={{ padding: "8px 10px" }}>История</Link>
                    </div>
                  </div>
                </ShiftCard>
              );
            })}
          </section>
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
        staff={staff.data}
        seatId={pending?.kind === "assign" ? pending.seat.seat_id : undefined}
        busy={assign.isPending}
        onClose={() => setPending(null)}
        onSubmit={(employeeId, comment) => pending?.kind === "assign" && assign.mutate({ seat: pending.seat, employeeId, comment })}
      />
    </>
  );
}
