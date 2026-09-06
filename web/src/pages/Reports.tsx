import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useOrgTz } from "../lib/cabinet";
import { addDaysKey, todayKey } from "../lib/tz";
import { DateRange, ErrorText } from "../lib/ui";

type Row = Record<string, string | number | null>;

function Table({ rows }: { rows: Row[] }) {
  if (rows.length === 0) return <p className="meta">Нет данных.</p>;
  const keys = Object.keys(rows[0]);
  return (
    <div className="scroll">
      <table>
        <thead><tr>{keys.map((k) => <th key={k}>{k}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{keys.map((k) => <td key={k}>{String(r[k] ?? "")}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

export default function Reports() {
  const today = todayKey(useOrgTz());
  const [range, setRange] = useState({ from: addDaysKey(today, -14), to: today });
  const [period, setPeriod] = useState(today);
  const staffing = useQuery({ queryKey: ["r-staffing", range], queryFn: () => api.get<Row[]>(`/reports/staffing?from=${range.from}&to=${range.to}`) });
  const absences = useQuery({ queryKey: ["r-absences", range], queryFn: () => api.get<Row[]>(`/reports/absences?from=${range.from}&to=${range.to}`) });
  const searches = useQuery({ queryKey: ["r-searches", range], queryFn: () => api.get<Row>(`/reports/searches?from=${range.from}&to=${range.to}`) });
  const hours = useQuery({ queryKey: ["r-hours", period], queryFn: () => api.get<Row[]>(`/reports/hours?period=${period}`) });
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
      <ErrorText error={staffing.error ?? absences.error ?? searches.error ?? hours.error} />
      <h2>Поиски замены</h2>
      {searches.data && <Table rows={[searches.data]} />}
      <h2>Укомплектованность</h2>
      <Table rows={staffing.data ?? []} />
      <h2>Невыходы</h2>
      <Table rows={absences.data ?? []} />
      <h2>Часы за учётный период</h2>
      <div className="row">
        <label>Дата внутри периода<input type="date" value={period} onChange={(e) => setPeriod(e.target.value)} /></label>
        <button className="secondary" onClick={() => void download()}>Скачать XLSX</button>
      </div>
      <Table rows={hours.data ?? []} />
    </>
  );
}
