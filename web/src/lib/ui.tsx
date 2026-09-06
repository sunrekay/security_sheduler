import { useState, type FormEvent } from "react";
import { ApiError } from "./api";
import { DatePicker } from "../components/DatePicker";

export function ErrorText({ error }: { error: unknown }) {
  if (!error) return null;
  const e = error as ApiError;
  // человеку — только текст причины; код и детали остаются в title для разработчика
  return <p className="error" title={e.code ? `${e.code} ${JSON.stringify(e.details ?? {})}` : undefined}>{e.message ?? String(error)}</p>;
}

export function useForm<T extends Record<string, string>>(initial: T) {
  const [values, setValues] = useState<T>(initial);
  const bind = (name: keyof T) => ({
    name: String(name),
    value: values[name],
    onChange: (event: FormEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
      setValues({ ...values, [name]: (event.target as HTMLInputElement).value }),
  });
  const set = (name: keyof T, value: string) => setValues({ ...values, [name]: value });
  return { values, bind, set, reset: () => setValues(initial) };
}

export function DateRange({ from, to, onChange }: { from: string; to: string; onChange: (from: string, to: string) => void }) {
  return (
    <div className="row dates">
      <DatePicker label="с" value={from} onChange={(day) => onChange(day, to)} />
      <DatePicker label="по" value={to} onChange={(day) => onChange(from, day)} />
    </div>
  );
}
