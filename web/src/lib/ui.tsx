import { useState, type FormEvent, type ReactNode } from "react";
import { ApiError, STATUS_LABEL, fmtTime, type Seat } from "./api";

export function ErrorText({ error }: { error: unknown }) {
  if (!error) return null;
  const e = error as ApiError;
  // человеку — только текст причины; код и детали остаются в title для разработчика
  return <p className="error" title={e.code ? `${e.code} ${JSON.stringify(e.details ?? {})}` : undefined}>{e.message ?? String(error)}</p>;
}

export function Badge({ status }: { status: Seat["version"]["status"] }) {
  return <span className={`badge ${status}`}>{STATUS_LABEL[status]}</span>;
}

export function SeatCard({ seat, children }: { seat: Seat; children?: ReactNode }) {
  return (
    <div className="card">
      <div className="row">
        <strong>
          {seat.duty.site_name} · {seat.duty.resource_name} · окно {seat.duty.window_code}
        </strong>
        <Badge status={seat.version.status} />
      </div>
      <div className="meta">
        {fmtTime(seat.duty.starts_at)} — {fmtTime(seat.duty.ends_at)} · место {seat.position} · версия {seat.version.version_no}
        {seat.version.reason_code ? ` · причина: ${seat.version.reason_code}` : ""}
      </div>
      {seat.warnings.length > 0 && <div className="warn">Предупреждения правил: {seat.warnings.join(", ")}</div>}
      {seat.version.rule_warnings.length > 0 && <div className="warn">Назначено с предупреждениями: {seat.version.rule_warnings.join(", ")}</div>}
      {children}
    </div>
  );
}

export function useForm<T extends Record<string, string>>(initial: T) {
  const [values, setValues] = useState<T>(initial);
  const bind = (name: keyof T) => ({
    name: String(name),
    value: values[name],
    onChange: (event: FormEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
      setValues({ ...values, [name]: (event.target as HTMLInputElement).value }),
  });
  return { values, bind, reset: () => setValues(initial) };
}

export function DateRange({ from, to, onChange }: { from: string; to: string; onChange: (from: string, to: string) => void }) {
  return (
    <div className="row">
      <label>
        с
        <input type="date" value={from} onChange={(e) => onChange(e.target.value, to)} />
      </label>
      <label>
        по
        <input type="date" value={to} onChange={(e) => onChange(from, e.target.value)} />
      </label>
    </div>
  );
}
