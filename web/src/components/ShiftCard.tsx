import type { ReactNode } from "react";
import type { Seat } from "../lib/api";
import { Clock, Moon, Pin } from "../lib/icons";
import { MONTHS_SHORT, WEEKDAYS, durationMinutes, hoursLabel, hoursOf, isNight, nightMinutes, span } from "../lib/format";
import { dayKey, keyParts, keyWeekday, todayKey } from "../lib/tz";
import { REPLACEMENT_MARK, STATUS_TEXT, STATUS_TONE, warningLabel } from "./labels";

export function StatusPill({ status }: { status: Seat["version"]["status"] }) {
  return <span className={`pill ${STATUS_TONE[status]}`}>{STATUS_TEXT[status]}</span>;
}

/** Карточка смены: дата и время — в зоне объекта (duty.timezone), не браузера. */
export function ShiftCard({ seat, children, onClick, showStatus = true }: { seat: Seat; children?: ReactNode; onClick?: () => void; showStatus?: boolean }) {
  const tz = seat.duty.timezone;
  const declined = seat.absence !== null && seat.version.employee_id === null; // ADR 0015: свой отказ, место ещё свободно
  const key = dayKey(seat.duty.starts_at, tz);
  const { m, d } = keyParts(key);
  const night = nightMinutes(seat.duty.starts_at, seat.duty.ends_at, tz);
  const today = key === todayKey(tz);
  const startMs = new Date(seat.duty.starts_at).getTime();
  const urgent = startMs - Date.now() < 24 * 3600000 && startMs > Date.now();
  return (
    <div className={`card shift fade-in${onClick ? " press" : ""}`} onClick={onClick} role={onClick ? "button" : undefined}>
      <div className={`date${today ? " today" : ""}`}>
        <span className="w">{WEEKDAYS[keyWeekday(key)]}</span>
        <span className="d">{d}</span>
        <span className="m">{MONTHS_SHORT[m - 1]}</span>
      </div>
      <div>
        <div className="title">
          <span>{seat.duty.site_name}</span>
          {showStatus && (declined ? <span className="pill bad">Отказ</span> : <StatusPill status={seat.version.status} />)}
          {seat.replacement && seat.version.employee_id === null && !declined && <span className="pill replace">{REPLACEMENT_MARK}</span>}
          {urgent && seat.version.employee_id === null && <span className="pill accent">срочно</span>}
        </div>
        <div className="sub">
          <Clock /> {span(seat.duty.starts_at, seat.duty.ends_at, tz)}
        </div>
        <div className="sub place">
          <Pin /> {seat.duty.resource_name}
        </div>
        <div className="sub">
          <span className="hours">смена {hoursLabel(durationMinutes(seat.duty.starts_at, seat.duty.ends_at))}</span>
          {night > 0 && (
            <span className="pill night">
              <Moon /> ночных {hoursOf(night)} ч
            </span>
          )}
          {isNight(seat.duty.starts_at, tz) && night === 0 && <span className="pill night">вечерняя</span>}
        </div>
        {seat.warnings.length > 0 && (
          <div className="sub">
            {seat.warnings.map((w) => (
              <span key={w} className="pill warn">{warningLabel(w)}</span>
            ))}
          </div>
        )}
        {seat.version.rule_warnings.length > 0 && (
          <div className="sub">
            {seat.version.rule_warnings.map((w) => (
              <span key={w} className="pill warn">{warningLabel(w)}</span>
            ))}
          </div>
        )}
      </div>
      {children && <div className="actions">{children}</div>}
    </div>
  );
}
