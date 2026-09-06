import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import { useCabinet, useOrgTz } from "../lib/cabinet";
import { addDaysKey, todayKey } from "../lib/tz";
import { ErrorText } from "../lib/ui";

type Row = Record<string, string | number | null>;

const SEARCH_LABEL: Record<string, string> = {
  total: "всего поисков",
  filled: "закрыто заменой",
  escalated: "эскалировано командиру",
  cancelled: "остановлено",
  active: "идут сейчас",
  median_fill_seconds: "время закрытия, медиана",
  p90_fill_seconds: "время закрытия, 90% случаев",
  urgent_median_fill_seconds: "срочные: время закрытия, медиана",
  calls: "звонков (с B-4)",
  cost_kopecks: "стоимость обзвона (с B-4)",
};

function formatValue(key: string, value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (key.endsWith("_seconds") && typeof value === "number") {
    const minutes = Math.round(value / 60);
    return minutes >= 60 ? `${Math.floor(minutes / 60)} ч ${minutes % 60} мин` : `${minutes} мин`;
  }
  if (key === "cost_kopecks" && typeof value === "number") return `${(value / 100).toFixed(2)} ₽`;
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

export default function OwnerDashboard() {
  const { base } = useCabinet();
  const today = todayKey(useOrgTz());
  const ahead = { from: today, to: addDaysKey(today, 7) };
  const behind = { from: addDaysKey(today, -14), to: today };
  const staffing = useQuery({ queryKey: ["r-staffing", ahead], queryFn: () => api.get<Row[]>(`/reports/staffing?from=${ahead.from}&to=${ahead.to}`) });
  const absences = useQuery({ queryKey: ["r-absences", behind], queryFn: () => api.get<Row[]>(`/reports/absences?from=${behind.from}&to=${behind.to}`) });
  const searches = useQuery({ queryKey: ["r-searches", behind], queryFn: () => api.get<Row>(`/reports/searches?from=${behind.from}&to=${behind.to}`) });
  const sum = (rows: Row[] | undefined, key: string) => (rows ?? []).reduce((acc, r) => acc + Number(r[key] ?? 0), 0);
  const total = sum(staffing.data, "total");
  const staffed = sum(staffing.data, "staffed") + sum(staffing.data, "completed");
  const open = sum(staffing.data, "open");
  const noShow = sum(absences.data, "no_show");
  const absent = sum(absences.data, "absences");
  return (
    <>
      <h1>Обзор</h1>
      <ErrorText error={staffing.error ?? absences.error ?? searches.error} />
      <div className="kpis">
        <div className="kpi"><span className="meta">Мест на 7 дней</span><strong>{total}</strong></div>
        <div className="kpi"><span className="meta">Укомплектовано</span><strong>{total ? Math.round((staffed / total) * 100) : 0}%</strong></div>
        <div className="kpi"><span className="meta">Открытых мест</span><strong className={open ? "warn" : ""}>{open}</strong></div>
        <div className="kpi"><span className="meta">Невыходов за 14 дней</span><strong>{absent}</strong><span className="meta">неявок без замены: {noShow}</span></div>
      </div>
      <h2>Поиски замены за 14 дней</h2>
      <div className="scroll">
        <table>
          <tbody>
            {Object.entries(searches.data ?? {}).map(([key, value]) => (
              <tr key={key}>
                <td>{SEARCH_LABEL[key] ?? key}</td>
                <td>{formatValue(key, value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="meta">
        Подробные таблицы и выгрузка часов в XLSX — в разделе <Link to={`${base}/reports`}>Сводки</Link>; открытые места и
        эскалации — в разделах <Link to={`${base}/duties`}>Наряды</Link> и <Link to={`${base}/searches`}>Поиски</Link>.
      </p>
    </>
  );
}
