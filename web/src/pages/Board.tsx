import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type ApiError, type Seat } from "../lib/api";
import { useOrgTz } from "../lib/cabinet";
import { addDaysKey, dayKey, diffDays, todayKey } from "../lib/tz";
import { useToast } from "../lib/toast";
import { keyLabel, isNight } from "../lib/format";
import { ShiftCard } from "../components/ShiftCard";
import { EmptyState, Skeleton } from "../components/EmptyState";
import { BottomSheet } from "../lib/sheet";
import { warningLabel } from "../components/labels";

type When = "all" | "today" | "tomorrow" | "week";
type Kind = "any" | "day" | "night";

export default function Board() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const tz = useOrgTz();
  const today = todayKey(tz);
  const range = { from: today, to: addDaysKey(today, 28) };
  const open = useQuery({ queryKey: ["board", range], queryFn: () => api.get<Seat[]>(`/seats/open?from=${range.from}&to=${range.to}`) });
  const [when, setWhen] = useState<When>("all");
  const [kind, setKind] = useState<Kind>("any");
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
      toast("bad", e.code === "SEAT_TAKEN" ? "Это место только что заняли" : e.message);
      queryClient.invalidateQueries({ queryKey: ["board"] });
    },
  });
  const items = useMemo(() => {
    return (open.data ?? []).filter((s) => {
      const off = diffDays(dayKey(s.duty.starts_at, s.duty.timezone), today);
      if (when === "today" && off !== 0) return false;
      if (when === "tomorrow" && off !== 1) return false;
      if (when === "week" && off > 6) return false;
      if (kind === "night" && !isNight(s.duty.starts_at, s.duty.timezone)) return false;
      if (kind === "day" && isNight(s.duty.starts_at, s.duty.timezone)) return false;
      return true;
    }).sort((a, b) => a.duty.starts_at.localeCompare(b.duty.starts_at));
  }, [open.data, when, kind, today]);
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
      <div className="between"><h1 style={{ marginBottom: 8 }}>Доска</h1>{open.data && <span className="pill brand">{open.data.length} свободных</span>}</div>
      <p className="meta">Все свободные места: и замены коллег, и посты, не закрытые графиком. Внеплановые отдельно — в разделе «Замены».</p>
      <div className="chips">
        {([["all", "Все"], ["today", "Сегодня"], ["tomorrow", "Завтра"], ["week", "Неделя"]] as [When, string][]).map(([k, label]) => (
          <button key={k} type="button" className={`chip${when === k ? " active" : ""}`} onClick={() => setWhen(k)}>{label}</button>
        ))}
        {([["any", "Любые"], ["day", "Дневные"], ["night", "Ночные"]] as [Kind, string][]).map(([k, label]) => (
          <button key={k} type="button" className={`chip${kind === k ? " active" : ""}`} onClick={() => setKind(k)}>{label}</button>
        ))}
      </div>
      {open.isLoading && <Skeleton count={3} />}
      {open.data && items.length === 0 && <EmptyState icon="shield" title="Свободных мест нет" text="Когда кому-то понадобится замена, место появится здесь и в ленте." />}
      {groups.map(([label, list]) => (
        <section key={label}>
          <h2>{label}</h2>
          {list.map((seat) => (
            <ShiftCard key={seat.seat_id} seat={seat} showStatus={false}>
              <button className="lg" onClick={() => setConfirming(seat)} disabled={book.isPending}>Взять смену</button>
            </ShiftCard>
          ))}
        </section>
      ))}
      <BottomSheet open={confirming !== null} title="Берёте эту смену?" onClose={() => setConfirming(null)}>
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
