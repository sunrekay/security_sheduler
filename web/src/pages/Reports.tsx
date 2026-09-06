import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useOrgTz } from "../lib/cabinet";
import { addDaysKey, keyParts, todayKey } from "../lib/tz";
import { hoursOf } from "../lib/format";
import { DateRange, ErrorText } from "../lib/ui";
import { DatePicker } from "../components/DatePicker";
import { REASON_TEXT, SEARCH_REPORT_LABEL, formatReportValue, label } from "../components/labels";

// Сводки словами (ADR 0016): русские заголовки, имена вместо идентификаторов, часы вместо минут.
interface StaffingRow { date: string; resource_id: string; site_name?: string; resource_name?: string; total: number; staffed: number; open: number; completed: number; no_show: number; replaced: number }
interface AbsenceRow { employee_id: string; employee_name?: string | null; absences: number; under_2h: number; "2h_12h": number; over_12h: number; reasons: Record<string, number>; no_show: number }
interface HoursRow { employee_id: string; employee_name?: string | null; paid_minutes: number; night_minutes: number; extra_shifts: number; norm_minutes: number | null; delta_minutes: number | null }
interface Column<T> { title: string; cell: (row: T) => ReactNode; num?: boolean }

const person = (name: string | null | undefined) => name ?? "сотрудник";
const hours = (minutes: number) => `${hoursOf(minutes)} ч`;
const signed = (minutes: number) => `${minutes > 0 ? "+" : ""}${hoursOf(minutes)} ч`;
const dateLabel = (key: string) => { const { d, m } = keyParts(key); return `${String(d).padStart(2, "0")}.${String(m).padStart(2, "0")}`; };
const reasons = (map: Record<string, number>) => Object.entries(map).map(([code, n]) => `${label(REASON_TEXT, code)}: ${n}`).join(", ") || "—";

function Table<T>({ rows, columns, empty = "Нет данных." }: { rows: T[] | undefined; columns: Column<T>[]; empty?: string }) {
  if (!rows) return <p className="meta">Загружаем…</p>;
  if (rows.length === 0) return <p className="meta">{empty}</p>;
  return (
    <div className="scroll">
      <table>
        <thead><tr>{columns.map((c) => <th key={c.title} className={c.num ? "num" : ""}>{c.title}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{columns.map((c) => <td key={c.title} className={c.num ? "num" : ""}>{c.cell(r)}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

const STAFFING: Column<StaffingRow>[] = [
  { title: "Дата", cell: (r) => dateLabel(r.date) },
  { title: "Объект · пост", cell: (r) => [r.site_name, r.resource_name].filter(Boolean).join(" · ") || "пост" },
  { title: "Мест", cell: (r) => r.total, num: true },
  { title: "Закрыто", cell: (r) => r.staffed, num: true },
  { title: "Свободно", cell: (r) => r.open, num: true },
  { title: "Отработано", cell: (r) => r.completed, num: true },
  { title: "Неявок", cell: (r) => r.no_show, num: true },
  { title: "Закрыто заменой", cell: (r) => r.replaced, num: true },
];
const ABSENCES: Column<AbsenceRow>[] = [
  { title: "Сотрудник", cell: (r) => person(r.employee_name) },
  { title: "Невыходов", cell: (r) => r.absences, num: true },
  { title: "Меньше 2 ч до смены", cell: (r) => r.under_2h, num: true },
  { title: "2–12 ч", cell: (r) => r["2h_12h"], num: true },
  { title: "Больше 12 ч", cell: (r) => r.over_12h, num: true },
  { title: "Причины", cell: (r) => reasons(r.reasons) },
  { title: "Неявок", cell: (r) => r.no_show, num: true },
];
const HOURS: Column<HoursRow>[] = [
  { title: "Сотрудник", cell: (r) => person(r.employee_name) },
  { title: "Оплачиваемые", cell: (r) => hours(r.paid_minutes), num: true },
  { title: "Ночные", cell: (r) => hours(r.night_minutes), num: true },
  { title: "Сверх графика", cell: (r) => r.extra_shifts, num: true },
  { title: "Норма", cell: (r) => (r.norm_minutes === null ? "—" : hours(r.norm_minutes)), num: true },
  { title: "Отклонение", cell: (r) => (r.delta_minutes === null ? "—" : signed(r.delta_minutes)), num: true },
];

export default function Reports() {
  const today = todayKey(useOrgTz());
  const [range, setRange] = useState({ from: addDaysKey(today, -14), to: today });
  const [period, setPeriod] = useState(today);
  const staffing = useQuery({ queryKey: ["r-staffing", range], queryFn: () => api.get<StaffingRow[]>(`/reports/staffing?from=${range.from}&to=${range.to}`) });
  const absences = useQuery({ queryKey: ["r-absences", range], queryFn: () => api.get<AbsenceRow[]>(`/reports/absences?from=${range.from}&to=${range.to}`) });
  const searches = useQuery({ queryKey: ["r-searches", range], queryFn: () => api.get<Record<string, unknown>>(`/reports/searches?from=${range.from}&to=${range.to}`) });
  const hoursRows = useQuery({ queryKey: ["r-hours", period], queryFn: () => api.get<HoursRow[]>(`/reports/hours?period=${period}`) });
  const download = async () => {
    const blob = await api.blob(`/reports/hours?period=${period}&format=xlsx`);
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `hours-${period}.xlsx`;
    a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <>
      <h1>Сводки</h1>
      <DateRange from={range.from} to={range.to} onChange={(from, to) => setRange({ from, to })} />
      <ErrorText error={staffing.error ?? absences.error ?? searches.error ?? hoursRows.error} />
      <h2>Поиски замены</h2>
      {searches.data && (
        <div className="scroll">
          <table>
            <tbody>
              {Object.entries(searches.data).filter(([key, value]) => !["calls", "cost_kopecks"].includes(key) || Number(value) > 0).map(([key, value]) => (
                <tr key={key}><td>{SEARCH_REPORT_LABEL[key] ?? key}</td><td>{formatReportValue(key, value)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h2>Укомплектованность</h2>
      <Table rows={staffing.data} columns={STAFFING} empty="За период нарядов нет." />
      <h2>Невыходы</h2>
      <Table rows={absences.data} columns={ABSENCES} empty="Невыходов не было." />
      <h2>Часы за учётный период</h2>
      <div className="row">
        <DatePicker label="Дата внутри периода" value={period} onChange={(day) => setPeriod(day as typeof period)} />
        <button className="secondary" onClick={() => void download()}>Скачать XLSX</button>
      </div>
      {hoursRows.data?.some((r) => r.norm_minutes === null) && (
        <p className="warn">Производственный календарь за этот период не загружен: норма и отклонение не считаются. Нормы грузит задача load_calendar_norms.</p>
      )}
      <Table rows={hoursRows.data} columns={HOURS} empty="Смен в периоде нет." />
    </>
  );
}
