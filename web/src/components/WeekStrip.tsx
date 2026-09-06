import { keyParts, keyWeekday, type DayKey } from "../lib/tz";
import { WEEKDAYS } from "../lib/format";

export type DayDot = "shift" | "night" | "open" | "declined";
export interface WeekDay { key: DayKey; dots: DayDot[] }

export function WeekStrip({ days, today, selected, onSelect }: { days: WeekDay[]; today: DayKey; selected: DayKey | null; onSelect: (d: DayKey | null) => void }) {
  return (
    <div className="week" role="tablist" aria-label="Неделя">
      {days.map((day) => {
        const active = selected === day.key;
        return (
          <button
            key={day.key}
            type="button"
            className={`${day.key === today ? "today" : ""}${active ? " active" : ""}`}
            onClick={() => onSelect(active ? null : day.key)}
            aria-pressed={active}
          >
            <span className="w">{WEEKDAYS[keyWeekday(day.key)]}</span>
            <span className="d">{keyParts(day.key).d}</span>
            <span className="dots">{day.dots.slice(0, 3).map((dot, i) => <i key={i} className={dot === "shift" ? "" : dot} />)}</span>
          </button>
        );
      })}
    </div>
  );
}
