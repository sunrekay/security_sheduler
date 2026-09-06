import { useMemo, useState, type KeyboardEvent, type ReactNode } from "react";
import { ArrowLeft, Check, ChevronRight, Clock, X } from "../lib/icons";
import { addDaysKey, addMonthsKey, compareKeys, daysInMonth, keyOf, keyParts, keyWeekday, monthKey, type DayKey } from "../lib/tz";
import { MONTHS, MONTHS_GEN, WEEKDAYS_FULL, plural } from "../lib/format";
import { NEED_REPLACEMENT_SHORT, STATUS_SHORT } from "./labels";

/** Команда: укомплектованность нарядов дня (командир, администратор, график подчинённого). */
export interface DaySummary {
  duties: number; // нарядов в дне (уникальные duty_id, без отменённых)
  total: number; // мест в них
  staffed: number; // planned + confirmed
  confirmed: number; // сотрудник подтвердил (ADR 0017)
  unconfirmed: number; // planned: ещё не подтвердил — состояние по умолчанию
  open: number; // open + searching
  alert: number; // escalated + no_show
  done: number; // completed
}
const EMPTY: DaySummary = { duties: 0, total: 0, staffed: 0, confirmed: 0, unconfirmed: 0, open: 0, alert: 0, done: 0 };
/** Свои смены (ADR 0015): статус смены сотрудника, а не укомплектованность. */
export interface MineSummary {
  shifts: number;
  planned: number; // ждёт подтверждения — состояние по умолчанию
  confirmed: number;
  declined: number; // свой отказ, место ещё свободно
  noShow: number;
  done: number;
}
const EMPTY_MINE: MineSummary = { shifts: 0, planned: 0, confirmed: 0, declined: 0, noShow: 0, done: 0 };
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

/** Команда (ADR 0017): красный — нужна замена или внимание, жёлтый — кто-то не подтвердил, зелёный — все подтвердили. */
export function toneOf(s: DaySummary | undefined): Tone {
  if (!s || s.total === 0) return "none";
  if (s.alert > 0 || s.open > 0) return "bad";
  if (s.unconfirmed > 0) return "warn";
  if (s.staffed > 0) return "ok";
  return s.done > 0 ? "done" : "none";
}

/** Свои смены: красный — отказ или неявка, жёлтый — ждёт подтверждения, зелёный — подтверждена, синий — отработана. */
export function toneOfMine(s: MineSummary | undefined): Tone {
  if (!s || s.shifts === 0) return "none";
  if (s.declined > 0 || s.noShow > 0) return "bad";
  if (s.planned > 0) return "warn";
  if (s.confirmed > 0) return "ok";
  return s.done > 0 ? "done" : "none";
}

/** «12 нарядов, 24 места, 3 нужна замена, 2 ждут подтверждения» — для подписи дня и читалок. */
export function describeSummary(s: DaySummary | undefined): string {
  if (!s || s.total === 0) return "нарядов нет";
  const need = s.open + s.alert;
  const parts = [`${s.duties} ${plural(s.duties, ["наряд", "наряда", "нарядов"])}`, `${s.total} ${plural(s.total, ["место", "места", "мест"])}`];
  if (need) parts.push(`${need} нужна замена`);
  if (s.unconfirmed) parts.push(`${s.unconfirmed} ${plural(s.unconfirmed, ["ждёт подтверждения", "ждут подтверждения", "ждут подтверждения"])}`);
  if (!need && !s.unconfirmed && s.staffed) parts.push("все подтверждены");
  if (s.done) parts.push(`${s.done} отработано`);
  return parts.join(", ");
}

/** «2 смены: 1 подтверждена, 1 отказ» — подпись дня и итог месяца в режиме своих смен. */
export function describeMine(s: MineSummary | undefined): string {
  if (!s || s.shifts === 0) return "смен нет";
  const parts: string[] = [];
  if (s.confirmed) parts.push(`${s.confirmed} ${plural(s.confirmed, ["подтверждена", "подтверждены", "подтверждены"])}`);
  if (s.planned) parts.push(`${s.planned} ${plural(s.planned, ["ждёт подтверждения", "ждут подтверждения", "ждут подтверждения"])}`);
  if (s.declined) parts.push(`${s.declined} ${plural(s.declined, ["отказ", "отказа", "отказов"])}`);
  if (s.noShow) parts.push(`${s.noShow} ${plural(s.noShow, ["неявка", "неявки", "неявок"])}`);
  if (s.done) parts.push(`${s.done} ${plural(s.done, ["отработана", "отработаны", "отработаны"])}`);
  return `${s.shifts} ${plural(s.shifts, ["смена", "смены", "смен"])}: ${parts.join(", ")}`;
}

function TeamFacts({ s, compact }: { s: DaySummary; compact: boolean }) {
  const need = s.open + s.alert;
  const calm = need === 0 && s.unconfirmed === 0;
  return (
    <span className="facts" aria-hidden="true">
      {calm && <span className={`mark ${s.done > 0 && s.staffed === 0 ? "done" : "ok"}`}><Check /> {compact ? "" : `${s.duties}`}</span>}
      {need > 0 && <span className="cnt bad">{need}{!compact && <span className="lbl"> {NEED_REPLACEMENT_SHORT}</span>}</span>}
      {s.unconfirmed > 0 && <span className="cnt warn">{s.unconfirmed}{!compact && <span className="lbl"> {STATUS_SHORT.planned}</span>}</span>}
      {!compact && !calm && <span className="cnt muted">{s.duties} {plural(s.duties, ["наряд", "наряда", "нарядов"])}</span>}
    </span>
  );
}

function MineFacts({ s }: { s: MineSummary }) {
  return (
    <span className="facts" aria-hidden="true">
      {(s.declined > 0 || s.noShow > 0) && <span className="mark bad"><X /></span>}
      {s.planned > 0 && <span className="mark warn"><Clock /></span>}
      {s.confirmed > 0 && <span className="mark ok"><Check /></span>}
      {s.done > 0 && <span className="mark done"><Check /></span>}
    </span>
  );
}

/** Ячейка дня: тон заливки, подпись для читалок и знаки внутри клетки. */
export interface Cell { tone: Tone; text: string; facts: ReactNode }

/** Месяц как тепловая карта: команда (`summaries`), свои смены (`mine`, ADR 0015) или своя раскраска (`paint`, ADR 0024). */
export function MonthCalendar({
  month,
  today,
  onMonthChange,
  selected,
  onSelect,
  summaries,
  mine,
  paint,
  title: ownTitle,
  compact = false,
  loading = false,
  legend = true,
}: {
  month: DayKey;
  today: DayKey;
  onMonthChange: (m: DayKey) => void;
  selected: DayKey | null;
  onSelect: (d: DayKey) => void;
  summaries?: Map<DayKey, DaySummary>;
  mine?: Map<DayKey, MineSummary>;
  paint?: (day: DayKey) => Cell;
  title?: string;
  compact?: boolean;
  loading?: boolean;
  legend?: boolean | ReactNode;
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
  const inGrid = (key: DayKey) => monthOf(key) === monthKey(month);
  const monthTotals = useMemo(() => {
    const acc: DaySummary = { ...EMPTY };
    for (const k of grid.days) {
      const s = inGrid(k) ? summaries?.get(k) : undefined;
      if (!s) continue;
      acc.duties += s.duties; acc.total += s.total; acc.staffed += s.staffed; acc.confirmed += s.confirmed; acc.unconfirmed += s.unconfirmed; acc.open += s.open; acc.alert += s.alert; acc.done += s.done;
    }
    return acc;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [grid, month, summaries]);
  const mineTotals = useMemo(() => {
    const acc: MineSummary = { ...EMPTY_MINE };
    for (const k of grid.days) {
      const s = inGrid(k) ? mine?.get(k) : undefined;
      if (!s) continue;
      acc.shifts += s.shifts; acc.planned += s.planned; acc.confirmed += s.confirmed; acc.declined += s.declined; acc.noShow += s.noShow; acc.done += s.done;
    }
    return acc;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [grid, month, mine]);
  const cellOf = (key: DayKey): Cell => {
    if (paint) return paint(key);
    if (mine) {
      const s = mine.get(key);
      return { tone: toneOfMine(s), text: describeMine(s), facts: s && s.shifts > 0 ? <MineFacts s={s} /> : null };
    }
    const s = summaries?.get(key);
    return { tone: toneOf(s), text: describeSummary(s), facts: s && s.total > 0 ? <TeamFacts s={s} compact={compact} /> : null };
  };
  const title = ownTitle
    ? ownTitle
    : mine
    ? mineTotals.shifts > 0 && describeMine(mineTotals)
    : monthTotals.total > 0 && (
        `${monthTotals.duties} ${plural(monthTotals.duties, ["наряд", "наряда", "нарядов"])}` +
        (monthTotals.open + monthTotals.alert ? ` · ${monthTotals.open + monthTotals.alert} нужна замена` : "") +
        (monthTotals.unconfirmed ? ` · ${monthTotals.unconfirmed} ${plural(monthTotals.unconfirmed, ["ждёт подтверждения", "ждут подтверждения", "ждут подтверждения"])}` : "") +
        (!(monthTotals.open + monthTotals.alert) && !monthTotals.unconfirmed && monthTotals.staffed ? " · все подтверждены" : "")
      );
  const { y, m } = keyParts(month);
  return (
    <section className={`cal${compact ? " compact" : ""}${loading ? " loading" : ""}`} aria-label={paint ? "Календарь графика" : mine ? "Календарь смен" : "Календарь нарядов"}>
      <div className="cal-head">
        <button type="button" className="ghost icon" aria-label="Предыдущий месяц" onClick={() => shift(-1)}><ArrowLeft /></button>
        <div className="cal-title">
          <strong>{MONTHS[m - 1]} {y}</strong>
          {title && <span className="meta">{title}</span>}
        </div>
        <button type="button" className="ghost" onClick={() => { setDirection(compareKeys(month, today) < 0 ? "left" : "right"); onMonthChange(monthKey(today)); onSelect(today); }}>Сегодня</button>
        <button type="button" className="ghost icon" aria-label="Следующий месяц" onClick={() => shift(1)}><ChevronRight /></button>
      </div>
      <div className="cal-weekdays" aria-hidden="true">{WEEKDAYS_MON.map((w) => <span key={w}>{w}</span>)}</div>
      <div key={monthKey(month)} className={`cal-grid slide-${direction}`} role="grid" onKeyDown={onKey}>
        {grid.days.map((key, i) => {
          const cell = cellOf(key);
          const inMonth = inGrid(key);
          const isSelected = selected === key;
          const isToday = key === today;
          const { m: mm, d } = keyParts(key);
          return (
            <button
              type="button"
              key={key}
              data-day={key}
              role="gridcell"
              aria-selected={isSelected}
              aria-label={`${d} ${MONTHS_GEN[mm - 1]}: ${cell.text}, ${WEEKDAYS_FULL[keyWeekday(key)]}`}
              tabIndex={isSelected || (!selected && isToday) ? 0 : -1}
              className={`cal-day tone-${cell.tone}${inMonth ? "" : " out"}${isToday ? " today" : ""}${isSelected ? " selected" : ""}`}
              style={{ animationDelay: `${Math.min(i, 41) * 8}ms` }}
              onClick={() => { if (!inMonth) shift(compareKeys(key, month) < 0 ? -1 : 1); onSelect(key); }}
            >
              <span className="n">{d}</span>
              {cell.facts}
            </button>
          );
        })}
      </div>
      {legend !== true && legend !== false && <div className="cal-legend" aria-hidden="true">{legend}</div>}
      {legend === true && <div className="cal-legend" aria-hidden="true">
        {mine ? (
          <><span><i className="warn" /> ждёт подтверждения</span><span><i className="ok" /> подтверждена</span><span><i className="bad" /> отказ</span><span><i className="done" /> отработана</span></>
        ) : (
          <><span><i className="ok" /> все подтверждены, число — наряды</span><span><i className="warn" /> не подтверждено</span><span><i className="bad" /> нужна замена</span><span><i className="done" /> отработано</span></>
        )}
      </div>}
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
    if (st === "planned") { s.staffed += 1; s.unconfirmed += 1; }
    else if (st === "confirmed") { s.staffed += 1; s.confirmed += 1; }
    else if (st === "open" || st === "searching") s.open += 1;
    else if (st === "escalated" || st === "no_show") s.alert += 1;
    else if (st === "completed") s.done += 1;
    map.set(key, s);
  }
  return map;
}

/** Свои смены по дням (ADR 0015): свой отказ — место без сотрудника с `absence`; чужие места напарников не считаются. */
export function summarizeMine(
  seats: { duty: { starts_at: string; timezone: string }; version: { status: string; employee_id: string | null }; absence: unknown | null }[],
  dayOf: (iso: string, tz: string) => DayKey,
  employeeId: string,
): Map<DayKey, MineSummary> {
  const map = new Map<DayKey, MineSummary>();
  for (const seat of seats) {
    const st = seat.version.status;
    const declined = seat.absence !== null && seat.version.employee_id === null;
    if (st === "cancelled" || (!declined && seat.version.employee_id !== employeeId)) continue;
    const key = dayOf(seat.duty.starts_at, seat.duty.timezone);
    const s = map.get(key) ?? { ...EMPTY_MINE };
    s.shifts += 1;
    if (declined) s.declined += 1;
    else if (st === "planned") s.planned += 1;
    else if (st === "confirmed") s.confirmed += 1;
    else if (st === "no_show") s.noShow += 1;
    else if (st === "completed") s.done += 1;
    map.set(key, s);
  }
  return map;
}
