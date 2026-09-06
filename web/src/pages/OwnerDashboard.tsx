import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import { useCabinet, useOrgTz } from "../lib/cabinet";
import { addDaysKey, todayKey } from "../lib/tz";
import { ErrorText } from "../lib/ui";

import { SEARCH_REPORT_LABEL, formatReportValue } from "../components/labels";

type Row = Record<string, string | number | null>;

export default function OwnerDashboard() {
  const { base } = useCabinet();
  const today = todayKey(useOrgTz());
  const ahead = { from: today, to: addDaysKey(today, 7) };
  const behind = { from: addDaysKey(today, -14), to: today };
  const staffing = useQuery({ queryKey: ["r-staffing", ahead], queryFn: () => api.get<Row[]>(`/reports/staffing?from=${ahead.from}&to=${ahead.to}`) });
  const absences = useQuery({ queryKey: ["r-absences", behind], queryFn: () => api.get<Row[]>(`/reports/absences?from=${behind.from}&to=${behind.to}`) });
  const searches = useQuery({ queryKey: ["r-searches", behind], queryFn: () => api.get<Row>(`/reports/searches?from=${behind.from}&to=${behind.to}`) });
  const hours = useQuery({ queryKey: ["r-hours", today], queryFn: () => api.get<Row[]>(`/reports/hours?period=${today}`) });
  const normMissing = (hours.data ?? []).some((r) => r.norm_minutes === null); // ADR 0020: календарь не загружен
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
      {normMissing && <p className="warn">Производственный календарь на этот период не загружен: в сводке часов нет нормы и отклонений.</p>}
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
            {Object.entries(searches.data ?? {}).filter(([key, value]) => !["calls", "cost_kopecks"].includes(key) || Number(value) > 0).map(([key, value]) => (
              <tr key={key}>
                <td>{SEARCH_REPORT_LABEL[key] ?? key}</td>
                <td>{formatReportValue(key, value)}</td>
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
