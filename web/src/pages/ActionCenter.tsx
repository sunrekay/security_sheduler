import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, type ApiError, type Me, type Search, type Seat } from "../lib/api";
import { useCabinet, useOrgTz } from "../lib/cabinet";
import { addDaysKey, todayKey } from "../lib/tz";
import { useToast } from "../lib/toast";
import { plural } from "../lib/format";
import { ErrorText } from "../lib/ui";
import { ShiftCard } from "../components/ShiftCard";
import { AssignSheet, type Person } from "../components/AssignSheet";
import { CandidatesSheet } from "../components/CandidatesSheet";
import { ConfirmSheet } from "../components/ConfirmSheet";
import { DeclineSheet } from "../components/DeclineSheet";
import { EmptyState, Skeleton } from "../components/EmptyState";

// Центр действий командира (ADR 0021): только то, что требует действия сейчас, из его области — места без
// людей, неподтверждённые смены и идущие смены без отметки выхода. Данные те же, что у нарядов и поисков.
type Pending = { kind: "assign"; seat: Seat } | { kind: "absence"; seat: Seat } | { kind: "no_show"; seat: Seat } | null;
const VACANT = new Set(["open", "searching", "escalated"]);
const HORIZON_DAYS = 7;
const UNCONFIRMED_WINDOW_MS = 48 * 3600000;

export default function ActionCenter({ me }: { me: Me }) {
  const { seatLink } = useCabinet();
  const toast = useToast();
  const queryClient = useQueryClient();
  const today = todayKey(useOrgTz());
  const range = { from: today, to: addDaysKey(today, HORIZON_DAYS) };
  const seats = useQuery({ queryKey: ["duties", range], queryFn: () => api.get<Seat[]>(`/duties?from=${range.from}&to=${range.to}`) });
  const searches = useQuery({ queryKey: ["searches"], queryFn: () => api.get<Search[]>("/searches?limit=100") });
  const staff = useQuery({ queryKey: ["assignable", me.role], queryFn: () => api.get<Person[]>("/me/subordinates") });
  const [pending, setPending] = useState<Pending>(null);
  const [candidates, setCandidates] = useState<Search | null>(null);
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["duties"] });
    queryClient.invalidateQueries({ queryKey: ["searches"] });
  };
  const fail = (e: ApiError) => { toast("bad", e.message); refresh(); };
  const done = (text: string) => () => { setPending(null); toast("ok", text); refresh(); };
  const assign = useMutation({
    mutationFn: ({ seat, employeeId, comment }: { seat: Seat; employeeId: string; comment: string }) =>
      api.post(`/seats/${seat.seat_id}/assign`, { base_version_no: seat.version.version_no, employee_id: employeeId, comment: comment || undefined }),
    onSuccess: done("Сотрудник назначен"),
    onError: fail,
  });
  const restart = useMutation({ mutationFn: (seat: Seat) => api.post(`/seats/${seat.seat_id}/search`), onSuccess: done("Поиск запущен заново"), onError: fail });
  const absence = useMutation({
    mutationFn: ({ seat, reason, comment }: { seat: Seat; reason: string; comment: string }) =>
      api.post(`/seats/${seat.seat_id}/absence`, { base_version_no: seat.version.version_no, reason_code: reason, comment: comment || undefined }),
    onSuccess: done("Невыход записан, место открыто"),
    onError: fail,
  });
  const attendance = useMutation({
    mutationFn: ({ seat, result }: { seat: Seat; result: "completed" | "no_show" }) =>
      api.post(`/seats/${seat.seat_id}/attendance`, { base_version_no: seat.version.version_no, result, search_replacement: result === "no_show" }),
    onSuccess: (_, v) => done(v.result === "completed" ? "Выход отмечен" : "Неявка записана, ищем замену на остаток")(),
    onError: fail,
  });

  const now = Date.now();
  const byStart = (a: Seat, b: Seat) => a.duty.starts_at.localeCompare(b.duty.starts_at);
  const searchBySeat = useMemo(() => new Map((searches.data ?? []).filter((s) => s.state === "active" || s.state === "escalated").map((s) => [s.seat_id, s])), [searches.data]);
  const phones = useMemo(() => new Map((staff.data ?? []).map((p) => [p.employee_id, p.phone ?? null])), [staff.data]);
  const vacant = useMemo(() => (seats.data ?? []).filter((s) => VACANT.has(s.version.status) && new Date(s.duty.ends_at).getTime() > now).sort(byStart), [seats.data, now]);
  const unconfirmed = useMemo(
    () => (seats.data ?? []).filter((s) => s.version.status === "planned" && new Date(s.duty.starts_at).getTime() > now && new Date(s.duty.starts_at).getTime() - now < UNCONFIRMED_WINDOW_MS).sort(byStart),
    [seats.data, now],
  );
  const running = useMemo(
    () => (seats.data ?? []).filter((s) => (s.version.status === "planned" || s.version.status === "confirmed") && new Date(s.duty.starts_at).getTime() <= now && new Date(s.duty.ends_at).getTime() > now).sort(byStart),
    [seats.data, now],
  );
  const loading = seats.isLoading || searches.isLoading;
  const calm = !loading && vacant.length === 0 && unconfirmed.length === 0 && running.length === 0;
  const person = (seat: Seat) => seat.version.employee_name ?? "сотрудник";
  return (
    <>
      <h1 style={{ marginBottom: 4 }}>Центр действий</h1>
      <p className="meta">
        {loading ? "Собираем, что требует внимания…" : `Нужна замена · ${vacant.length}, не подтвердили · ${unconfirmed.length}, идут сейчас · ${running.length}`}
      </p>
      <ErrorText error={seats.error ?? searches.error} />
      {loading && <Skeleton count={3} />}
      {calm && <EmptyState icon="shield" title="Всё закрыто" text="Ближайшую неделю замены не нужны, все подтвердили смены." />}

      {vacant.length > 0 && (
        <section>
          <h2>Нужна замена · {vacant.length}</h2>
          {vacant.map((seat) => {
            const search = searchBySeat.get(seat.seat_id) ?? null;
            const escalated = seat.version.status === "escalated";
            return (
              <ShiftCard key={seat.seat_id} seat={seat}>
                <div className="grid" style={{ gridColumn: "1 / -1", gap: 6 }}>
                  <div className="meta">
                    {search?.replaced_employee_name ?? seat.replaced_employee_name ? `заменяем: ${search?.replaced_employee_name ?? seat.replaced_employee_name}` : "пост не закрыт графиком"}
                    {search ? ` · ${search.candidates_eligible} ${plural(search.candidates_eligible, ["подходит", "подходят", "подходят"])}` : ""}
                  </div>
                  <div className="row">
                    <button onClick={() => setPending({ kind: "assign", seat })}>Назначить</button>
                    {(escalated || seat.version.status === "open") && <button className="secondary" onClick={() => restart.mutate(seat)} disabled={restart.isPending}>{escalated ? "Искать снова" : "Искать замену"}</button>}
                    {search && <button className="secondary" onClick={() => setCandidates(search)}>Кандидаты</button>}
                    <Link to={seatLink(seat.seat_id)} className="btn ghost">К месту</Link>
                  </div>
                </div>
              </ShiftCard>
            );
          })}
        </section>
      )}

      {unconfirmed.length > 0 && (
        <section>
          <h2>Не подтвердили · {unconfirmed.length}</h2>
          {unconfirmed.map((seat) => {
            const phone = seat.version.employee_id ? phones.get(seat.version.employee_id) : null;
            return (
              <ShiftCard key={seat.seat_id} seat={seat}>
                <div className="grid" style={{ gridColumn: "1 / -1", gap: 6 }}>
                  <div className="person">{person(seat)}</div>
                  <div className="row">
                    {phone && <a className="btn secondary" href={`tel:${phone}`}>Позвонить</a>}
                    <button className="secondary" onClick={() => setPending({ kind: "absence", seat })}>Невыход</button>
                    <Link to={seatLink(seat.seat_id)} className="btn ghost">К месту</Link>
                  </div>
                </div>
              </ShiftCard>
            );
          })}
        </section>
      )}

      {running.length > 0 && (
        <section>
          <h2>Идут сейчас · {running.length}</h2>
          {running.map((seat) => (
            <ShiftCard key={seat.seat_id} seat={seat}>
              <div className="grid" style={{ gridColumn: "1 / -1", gap: 6 }}>
                <div className="person">{person(seat)}</div>
                <div className="row">
                  <button onClick={() => attendance.mutate({ seat, result: "completed" })} disabled={attendance.isPending}>Вышел</button>
                  <button className="danger" onClick={() => setPending({ kind: "no_show", seat })}>Не вышел</button>
                  <Link to={seatLink(seat.seat_id)} className="btn ghost">К месту</Link>
                </div>
              </div>
            </ShiftCard>
          ))}
        </section>
      )}

      <AssignSheet
        open={pending?.kind === "assign"}
        staff={staff.data}
        seatId={pending?.kind === "assign" ? pending.seat.seat_id : undefined}
        busy={assign.isPending}
        onClose={() => setPending(null)}
        onSubmit={(employeeId, comment) => pending?.kind === "assign" && assign.mutate({ seat: pending.seat, employeeId, comment })}
      />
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
        onConfirm={() => pending?.kind === "no_show" && attendance.mutate({ seat: pending.seat, result: "no_show" })}
      />
      <CandidatesSheet search={candidates} onClose={() => setCandidates(null)} />
    </>
  );
}
