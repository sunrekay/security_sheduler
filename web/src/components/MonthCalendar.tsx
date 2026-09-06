import { useMemo, useState, type KeyboardEvent } from "react";
import { ArrowLeft, Check, ChevronRight } from "../lib/icons";
import { addDaysKey, addMonthsKey, compareKeys, daysInMonth, keyOf, keyParts, keyWeekday, monthKey, type DayKey } from "../lib/tz";
import { MONTHS, MONTHS_GEN, WEEKDAYS_FULL, plural } from "../lib/format";

export interface DaySummary {
  duties: number; // нарядов в дне (уникальные duty_id, без отменённых)
  total: number; // мест в них
  staffed: number; // planned + confirmed
  open: number; // open + searching
  alert: number; // escalated + no_show
  done: number; // completed
}
const EMPTY: DaySummary = { duties: 0, total: 0, staffed: 0, open: 0, alert: 0, done: 0 };
export type Tone = "ok" | "warn" | "bad" | "done" | "none";

const WEEKDAYS_MON = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"];

/** Сетка месяца с понедельника по воскресенье; всё — ключи дней, без объектов Date. */
export function monthGrid(month: DayKey): { start: DayKey; end: DayKey; days: DayKey[] } {
  const first = monthKey(month);
  const { y, m } = keyParts(first);
  const last = keyOf(y, m, daysInMonth(first));
  const start = addDaysKey(first, -((keyWeekday(first) + 6) % 7));
  const end = addDaysKey(last, (7 - keyWeekday(last)) % 7);
  const days: DayKey[] = [];
  for (let k = start; compareKeys(k, end) <= 0; k = addDaysKey(k, 1)) days.push(k);
  return { start, end, days };
}

export function toneOf(s: DaySummary | undefined): Tone {
  if (!s || s.total === 0) return "none";
  if (s.alert > 0) return "bad";
  if (s.open > 0) return "warn";
  if (s.done > 0 && s.staffed === 0) return "done";
  return "ok";
}

/** «12 нарядов, 24 места, 3 свободно, 1 требует внимания» — для подписи дня и читалок. */
export function describeSummary(s: DaySummary | undefined): string {
  if (!s || s.total === 0) return "нарядов нет";
  const parts = [`${s.duties} ${plural(s.duties, ["наряд", "наряда", "нарядов"])}`, `${s.total} ${plural(s.total, ["место", "места", "мест"])}`];
  if (s.open) parts.push(`${s.open} свободно`);
  if (s.alert) parts.push(`${s.alert} требует внимания`);
  if (s.done) parts.push(`${s.done} отработано`);
  if (!s.open && !s.alert && s.staffed) parts.push("все закрыты");
  return parts.join(", ");
}
function describe(key: DayKey, s: DaySummary | undefined): string {
  const { m, d } = keyParts(key);
  return `${d} ${MONTHS_GEN[m - 1]}: ${describeSummary(s)}`;
}

/** Месяц как тепловая карта укомплектованности: цвет + цифры, выбор дня, клавиши-стрелки. */
export function MonthCalendar({
  month,
  today,
  onMonthChange,
  selected,
  onSelect,
  summaries,
  compact = false,
  loading = false,
}: {
  month: DayKey;
  today: DayKey;
  onMonthChange: (m: DayKey) => void;
  selected: DayKey | null;
  onSelect: (d: DayKey) => void;
  summaries: Map<DayKey, DaySummary>;
  compact?: boolean;
  loading?: boolean;
}) {
  const grid = useMemo(() => monthGrid(month), [month]);
  const [direction, setDirection] = useState<"left" | "right">("left");
  const monthOf = (key: DayKey) => monthKey(key);
  const shift = (delta: number) => {
    setDirection(delta > 0 ? "left" : "right");
    onMonthChange(addMonthsKey(month, delta));
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const base = selected ?? today;
    const step: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
    if (!(e.key in step)) return;
    e.preventDefault();
    const next = addDaysKey(base, step[e.key]);
    if (monthOf(next) !== monthKey(month)) shift(compareKeys(next, base) < 0 ? -1 : 1);
    onSelect(next);
    window.requestAnimationFrame(() => document.querySelector<HTMLButtonElement>(`[data-day="${next}"]`)?.focus());
  };
  const monthTotals = useMemo(() => {
    const acc: DaySummary = { ...EMPTY };
    for (const k of grid.days) {
      if (monthOf(k) !== monthKey(month)) continue;
      const s = summaries.get(k);
      if (!s) continue;
      acc.duties += s.duties; acc.total += s.total; acc.staffed += s.staffed; acc.open += s.open; acc.alert += s.alert; acc.done += s.done;
    }
    return acc;
  }, [grid, month, summaries]);
  const { y, m } = keyParts(month);
  return (
    <section className={`cal${compact ? " compact" : ""}${loading ? " loading" : ""}`} aria-label="Календарь нарядов">
      <div className="cal-head">
        <button type="button" className="ghost icon" aria-label="Предыдущий месяц" onClick={() => shift(-1)}><ArrowLeft /></button>
        <div className="cal-title">
          <strong>{MONTHS[m - 1]} {y}</strong>
          {monthTotals.total > 0 && (
            <span className="meta">
              {monthTotals.duties} {plural(monthTotals.duties, ["наряд", "наряда", "нарядов"])}
              {monthTotals.open ? ` · ${monthTotals.open} свободно` : ""}
              {monthTotals.alert ? ` · ${monthTotals.alert} требует внимания` : ""}
              {!monthTotals.open && !monthTotals.alert ? " · все закрыты" : ""}
            </span>
          )}
        </div>
        <button type="button" className="ghost" onClick={() => { setDirection(compareKeys(month, today) < 0 ? "left" : "right"); onMonthChange(monthKey(today)); onSelect(today); }}>Сегодня</button>
        <button type="button" className="ghost icon" aria-label="Следующий месяц" onClick={() => shift(1)}><ChevronRight /></button>
      </div>
      <div className="cal-weekdays" aria-hidden="true">{WEEKDAYS_MON.map((w) => <span key={w}>{w}</span>)}</div>
      <div key={monthKey(month)} className={`cal-grid slide-${direction}`} role="grid" onKeyDown={onKey}>
        {grid.days.map((key, i) => {
          const s = summaries.get(key);
          const tone = toneOf(s);
          const inMonth = monthOf(key) === monthKey(month);
          const isSelected = selected === key;
          const isToday = key === today;
          const attention = s ? s.open + s.alert : 0;
          return (
            <button
              type="button"
              key={key}
              data-day={key}
              role="gridcell"
              aria-selected={isSelected}
              aria-label={`${describe(key, s)}, ${WEEKDAYS_FULL[keyWeekday(key)]}`}
              tabIndex={isSelected || (!selected && isToday) ? 0 : -1}
              className={`cal-day tone-${tone}${inMonth ? "" : " out"}${isToday ? " today" : ""}${isSelected ? " selected" : ""}`}
              style={{ animationDelay: `${Math.min(i, 41) * 8}ms` }}
              onClick={() => { if (!inMonth) shift(compareKeys(key, month) < 0 ? -1 : 1); onSelect(key); }}
            >
              <span className="n">{keyParts(key).d}</span>
              {s && s.total > 0 && (
                <span className="facts" aria-hidden="true">
                  {attention === 0 && <span className={`mark ${s.done > 0 && s.staffed === 0 ? "done" : "ok"}`}><Check /> {compact ? "" : `${s.duties}`}</span>}
                  {s.open > 0 && <span className="cnt warn">{s.open}{!compact && <span className="lbl"> своб.</span>}</span>}
                  {s.alert > 0 && <span className="cnt bad">{s.alert}{!compact && <span className="lbl"> вним.</span>}</span>}
                  {!compact && attention > 0 && <span className="cnt muted">{s.duties} {plural(s.duties, ["наряд", "наряда", "нарядов"])}</span>}
                </span>
              )}
            </button>
          );
        })}
      </div>
      <div className="cal-legend" aria-hidden="true">
        <span><i className="ok" /> все закрыты, число — наряды</span><span><i className="warn" /> свободно</span><span><i className="bad" /> внимание</span><span><i className="done" /> отработано</span>
      </div>
    </section>
  );
}

/** Сводка по дням: день смены — календарная дата её начала в зоне объекта. */
export function summarize(seats: { duty: { duty_id: string; starts_at: string; timezone: string }; version: { status: string } }[], dayOf: (iso: string, tz: string) => DayKey): Map<DayKey, DaySummary> {
  const map = new Map<DayKey, DaySummary>();
  for (const seat of seats) {
    const st = seat.version.status;
    if (st === "cancelled") continue;
    const key = dayOf(seat.duty.starts_at, seat.duty.timezone);
    const s = map.get(key) ?? { ...EMPTY, ids: new Set<string>() } as DaySummary & { ids: Set<string> };
    (s as DaySummary & { ids: Set<string> }).ids.add(seat.duty.duty_id);
    s.duties = (s as DaySummary & { ids: Set<string> }).ids.size;
    s.total += 1;
    if (st === "planned" || st === "confirmed") s.staffed += 1;
    else if (st === "open" || st === "searching") s.open += 1;
    else if (st === "escalated" || st === "no_show") s.alert += 1;
    else if (st === "completed") s.done += 1;
    map.set(key, s);
  }
  return map;
}
