import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type ApiError, type Seat } from "../lib/api";
import { useOrgTz } from "../lib/cabinet";
import { addDaysKey, dayKey, todayKey } from "../lib/tz";
import { useToast } from "../lib/toast";
import { isNight, keyLabel } from "../lib/format";
import { ShiftCard } from "../components/ShiftCard";
import { EmptyState, Skeleton } from "../components/EmptyState";
import { BottomSheet } from "../lib/sheet";
import { warningLabel } from "../components/labels";
import { Flame } from "../lib/icons";

export const PLANNING_LEAD_HOURS = 48; // порог владельца: заранее — от двух суток до начала

// ADR 0014: один раздел свободных мест. «Заранее» и «Срочно» — места коллег (replacement) по обе стороны порога,
// «Все» — весь список открытых мест периода, включая посты, которые график никем не закрыл.
type Mode = "ahead" | "soon" | "all";
type Kind = "any" | "day" | "night";

const HINT: Record<Mode, string> = {
  ahead: `Смены коллег, до которых от ${PLANNING_LEAD_HOURS} часов: можно спланировать.`,
  soon: `Смены коллег ближе ${PLANNING_LEAD_HOURS} часов до начала: нужны прямо сейчас.`,
  all: "Все свободные места периода, включая посты, которые график никем не закрыл.",
};
const EMPTY: Record<Mode, { title: string; text: string }> = {
  ahead: { title: "Замен пока нет", text: "Когда коллега откажется от смены, она появится здесь, а вам придёт уведомление." },
  soon: { title: "Срочных замен нет", text: "Ближайшие двое суток закрыты. Загляните в «Заранее»." },
  all: { title: "Свободных мест нет", text: "Все посты закрыты графиком. Освободится место — появится здесь, а вам придёт уведомление." },
};
const KINDS: [Kind, string][] = [
  ["any", "Любые"],
  ["day", "Дневные"],
  ["night", "Ночные"],
];

export default function Replacements() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const tz = useOrgTz();
  const today = todayKey(tz);
  const range = { from: today, to: addDaysKey(today, 28) };
  const open = useQuery({ queryKey: ["board", range], queryFn: () => api.get<Seat[]>(`/seats/open?from=${range.from}&to=${range.to}`) });
  const [mode, setMode] = useState<Mode>("ahead");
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
      toast("bad", e.code === "SEAT_TAKEN" ? "Эту смену только что взяли" : e.message);
      queryClient.invalidateQueries({ queryKey: ["board"] });
    },
  });
  const sorted = useMemo(() => [...(open.data ?? [])].sort((a, b) => a.duty.starts_at.localeCompare(b.duty.starts_at)), [open.data]);
  const threshold = Date.now() + PLANNING_LEAD_HOURS * 3600000; // сравнение моментов, без локальных дат
  const byMode: Record<Mode, Seat[]> = {
    ahead: sorted.filter((s) => s.replacement && new Date(s.duty.starts_at).getTime() >= threshold),
    soon: sorted.filter((s) => s.replacement && new Date(s.duty.starts_at).getTime() < threshold),
    all: sorted,
  };
  const chosen = useRef(false); // пока сотрудник не выбрал режим сам, открываем самое срочное из доступного
  useEffect(() => {
    if (chosen.current || !open.data) return;
    setMode(byMode.soon.length > 0 ? "soon" : byMode.ahead.length > 0 ? "ahead" : "all");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open.data]);
  const pick = (m: Mode) => { chosen.current = true; setMode(m); };
  const items = byMode[mode].filter((s) => kind === "any" || isNight(s.duty.starts_at, s.duty.timezone) === (kind === "night"));
  const groups = useMemo(() => {
    const map = new Map<string, Seat[]>();
    for (const s of items) {
      const label = keyLabel(dayKey(s.duty.starts_at, s.duty.timezone), today);
      map.set(label, [...(map.get(label) ?? []), s]);
    }
    return [...map.entries()];
  }, [items, today]);
  const empty = kind === "any" ? EMPTY[mode] : { title: kind === "night" ? "Ночных смен нет" : "Дневных смен нет", text: "Снимите фильтр, чтобы увидеть остальные." };
  return (
    <>
      <h1 style={{ marginBottom: 6 }}>Замены</h1>
      <p className="meta">Свободные смены: коллег, которые написали «не смогу», и посты без людей. Возьмите ту, что подходит, — командиру звонить не нужно.</p>
      <div className="segment block" role="tablist" style={{ marginBottom: 8 }}>
        <button type="button" role="tab" aria-selected={mode === "ahead"} className={mode === "ahead" ? "active" : ""} onClick={() => pick("ahead")}>
          Заранее · {byMode.ahead.length}
        </button>
        <button type="button" role="tab" aria-selected={mode === "soon"} className={mode === "soon" ? "active" : ""} onClick={() => pick("soon")}>
          <Flame width={16} height={16} /> Срочно · {byMode.soon.length}
        </button>
        <button type="button" role="tab" aria-selected={mode === "all"} className={mode === "all" ? "active" : ""} onClick={() => pick("all")}>
          Все · {byMode.all.length}
        </button>
      </div>
      <div className="chips">
        {KINDS.map(([k, label]) => (
          <button key={k} type="button" className={`chip${kind === k ? " active" : ""}`} aria-pressed={kind === k} onClick={() => setKind(k)}>
            {label}
          </button>
        ))}
      </div>
      <p className="meta">{HINT[mode]}</p>
      {open.isLoading && <Skeleton count={3} />}
      {open.data && items.length === 0 && <EmptyState icon="shield" title={empty.title} text={empty.text} />}
      {groups.map(([label, list]) => (
        <section key={label}>
          <h2>{label}</h2>
          {list.map((seat) => (
            <ShiftCard key={seat.seat_id} seat={seat} showStatus={false}>
              <button className="lg" onClick={() => setConfirming(seat)} disabled={book.isPending}>
                {seat.replacement ? "Выйти на замену" : "Взять смену"}
              </button>
            </ShiftCard>
          ))}
        </section>
      ))}
      <BottomSheet open={confirming !== null} title={confirming?.replacement ? "Выходите на эту смену?" : "Берёте эту смену?"} onClose={() => setConfirming(null)}>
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
