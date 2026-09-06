import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type ApiError, type Seat } from "../lib/api";
import { useOrgTz } from "../lib/cabinet";
import { addDaysKey, dayKey, todayKey } from "../lib/tz";
import { useToast } from "../lib/toast";
import { keyLabel } from "../lib/format";
import { ShiftCard } from "../components/ShiftCard";
import { EmptyState, Skeleton } from "../components/EmptyState";
import { BottomSheet } from "../lib/sheet";
import { warningLabel } from "../components/labels";
import { Flame } from "../lib/icons";

export const PLANNING_LEAD_HOURS = 48; // порог владельца: заранее — от двух суток до начала

export default function Replacements() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const tz = useOrgTz();
  const today = todayKey(tz);
  const range = { from: today, to: addDaysKey(today, 28) };
  const open = useQuery({ queryKey: ["board", range], queryFn: () => api.get<Seat[]>(`/seats/open?from=${range.from}&to=${range.to}`) });
  const [urgent, setUrgent] = useState(false);
  const [confirming, setConfirming] = useState<Seat | null>(null);
  const book = useMutation({
    mutationFn: (seat: Seat) => api.post(`/seats/${seat.seat_id}/book`, { base_version_no: seat.version.version_no }),
    onSuccess: () => {
      setConfirming(null);
      toast("ok", "Смена ваша. Она уже в разделе «Смены»");
      queryClient.invalidateQueries({ queryKey: ["board"] });
      queryClient.invalidateQueries({ queryKey: ["my-seats"] });
    },
    onError: (e: ApiError) => {
      setConfirming(null);
      toast("bad", e.code === "SEAT_TAKEN" ? "Эту смену только что взяли" : e.message);
      queryClient.invalidateQueries({ queryKey: ["board"] });
    },
  });
  const replacements = useMemo(() => (open.data ?? []).filter((s) => s.replacement).sort((a, b) => a.duty.starts_at.localeCompare(b.duty.starts_at)), [open.data]);
  const threshold = Date.now() + PLANNING_LEAD_HOURS * 3600000;
  const ahead = replacements.filter((s) => new Date(s.duty.starts_at).getTime() >= threshold);
  const soon = replacements.filter((s) => new Date(s.duty.starts_at).getTime() < threshold);
  const items = urgent ? soon : ahead;
  const groups = useMemo(() => {
    const map = new Map<string, Seat[]>();
    for (const s of items) {
      const label = keyLabel(dayKey(s.duty.starts_at, s.duty.timezone), today);
      map.set(label, [...(map.get(label) ?? []), s]);
    }
    return [...map.entries()];
  }, [items, today]);
  return (
    <>
      <h1 style={{ marginBottom: 6 }}>Замены</h1>
      <p className="meta">Смены коллег, которые написали «не смогу». Возьмите ту, что подходит, — командиру звонить не нужно.</p>
      <div className="row" style={{ marginBottom: 12 }}>
        <div className="segment" role="tablist">
          <button type="button" className={urgent ? "" : "active"} onClick={() => setUrgent(false)}>Заранее · {ahead.length}</button>
          <button type="button" className={urgent ? "active" : ""} onClick={() => setUrgent(true)}><Flame width={16} height={16} /> Срочно · {soon.length}</button>
        </div>
      </div>
      <p className="meta">{urgent ? `Меньше ${PLANNING_LEAD_HOURS} часов до начала: нужны прямо сейчас.` : `От ${PLANNING_LEAD_HOURS} часов до начала: можно спланировать.`}</p>
      {open.isLoading && <Skeleton count={3} />}
      {open.data && items.length === 0 && (
        <EmptyState icon="shield" title={urgent ? "Срочных замен нет" : "Замен пока нет"} text="Когда коллега откажется от смены, она появится здесь, а вам придёт уведомление." />
      )}
      {groups.map(([label, list]) => (
        <section key={label}>
          <h2>{label}</h2>
          {list.map((seat) => (
            <ShiftCard key={seat.seat_id} seat={seat} showStatus={false}>
              <button className="lg" onClick={() => setConfirming(seat)} disabled={book.isPending}>Выйти на замену</button>
            </ShiftCard>
          ))}
        </section>
      ))}
      <BottomSheet open={confirming !== null} title="Выходите на эту смену?" onClose={() => setConfirming(null)}>
        {confirming && (
          <>
            <ShiftCard seat={confirming} showStatus={false} />
            {confirming.warnings.length > 0 && (
              <p className="warn">Есть предупреждения: {confirming.warnings.map(warningLabel).join(", ")}. Командир увидит их при назначении.</p>
            )}
            <button className="lg block" disabled={book.isPending} onClick={() => book.mutate(confirming)}>Да, выйду</button>
            <button className="ghost block" style={{ marginTop: 6 }} onClick={() => setConfirming(null)}>Передумал</button>
          </>
        )}
      </BottomSheet>
    </>
  );
}
