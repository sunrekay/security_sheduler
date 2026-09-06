import { useEffect, useState } from "react";
import type { Seat } from "../lib/api";
import { Clock, Moon, Pin, Shield } from "../lib/icons";
import { countdown, durationMinutes, hoursLabel, isNight, span } from "../lib/format";
import { STATUS_TEXT } from "./labels";

export function HeroShift({ seat, busy, onConfirm, onDecline }: { seat: Seat; busy?: boolean; onConfirm: () => void; onDecline: () => void }) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 30000);
    return () => window.clearInterval(id);
  }, []);
  const tz = seat.duty.timezone;
  const start = new Date(seat.duty.starts_at), end = new Date(seat.duty.ends_at);
  const live = now >= start && now < end;
  const progress = live ? Math.min(100, Math.round(((now.getTime() - start.getTime()) / (end.getTime() - start.getTime())) * 100)) : 0;
  const night = isNight(seat.duty.starts_at, tz);
  const status = seat.version.status;
  return (
    <section className={`hero${live ? " live" : night ? " night" : ""}`}>
      <div className="eyebrow">{live ? "Смена идёт" : "Ближайшая смена"}</div>
      <div className="when">{countdown(seat.duty.starts_at, seat.duty.ends_at, tz, now)}</div>
      <div className="where">
        <Pin /> {seat.duty.site_name} · {seat.duty.resource_name}
      </div>
      <div className="facts">
        <span className="pill"><Clock /> {span(seat.duty.starts_at, seat.duty.ends_at, tz)}</span>
        <span className="pill">{hoursLabel(durationMinutes(seat.duty.starts_at, seat.duty.ends_at))}</span>
        {night && <span className="pill"><Moon /> ночная</span>}
        <span className="pill"><Shield /> {STATUS_TEXT[status]}</span>
      </div>
      {live ? (
        <div className="progress"><i style={{ width: `${progress}%` }} /></div>
      ) : (
        <div className="actions">
          {status === "planned" && (
            <button className="primary" disabled={busy} onClick={onConfirm}>Выйду</button>
          )}
          {(status === "planned" || status === "confirmed") && (
            <button className="ghost" disabled={busy} onClick={onDecline}>Не смогу</button>
          )}
        </div>
      )}
    </section>
  );
}
