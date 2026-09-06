import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, fmtTime, type Search } from "../lib/api";
import { useCabinet } from "../lib/cabinet";
import { ErrorText } from "../lib/ui";

const STAGE: Record<string, string> = { board: "доска", messenger: "мессенджер", voice: "обзвон", escalated: "эскалация" };
const STATE: Record<string, string> = { active: "идёт", filled: "закрыт", escalated: "эскалирован", cancelled: "остановлен" };
const CLOSE: Record<string, string> = { booked: "взяли с доски", accepted: "приняли предложение", manual: "назначил командир", cutoff: "по сроку", exhausted: "кандидаты кончились", stopped: "остановлен", cancelled: "наряд отменён" };

interface Detail {
  search: Search;
  candidates: { employee_id: string; rank: number | null; in_team: boolean; excluded_by: string[]; warnings: string[]; extra_shifts_in_period: number; rest_before_minutes: number | null }[];
  offers: { offer_id: string; employee_id: string; channel: string; answer: string | null }[];
}

export default function Searches() {
  const [state, setState] = useState("active");
  const [selected, setSelected] = useState<string | null>(null);
  const { seatLink } = useCabinet();
  const queryClient = useQueryClient();
  const list = useQuery({ queryKey: ["searches", state], queryFn: () => api.get<Search[]>(`/searches?limit=100${state ? `&state=${state}` : ""}`) });
  const detail = useQuery({ queryKey: ["search", selected], queryFn: () => api.get<Detail>(`/searches/${selected}`), enabled: Boolean(selected) });
  const stop = useMutation({ mutationFn: (id: string) => api.post(`/searches/${id}/stop`), onSuccess: () => queryClient.invalidateQueries({ queryKey: ["searches"] }) });
  return (
    <>
      <h1>Поиски замены</h1>
      <div className="row">
        <select value={state} onChange={(e) => setState(e.target.value)}>
          <option value="active">активные</option>
          <option value="filled">закрытые</option>
          <option value="escalated">эскалированные</option>
          <option value="cancelled">отменённые</option>
          <option value="">все</option>
        </select>
      </div>
      <ErrorText error={list.error ?? stop.error ?? detail.error} />
      <div className="scroll">
        <table>
          <thead><tr><th>Открыт</th><th>Этап</th><th>Срочный</th><th>Срок</th><th>Состояние</th><th></th></tr></thead>
          <tbody>
            {list.data?.map((s) => (
              <tr key={s.search_id}>
                <td>{fmtTime(s.opened_at)}</td>
                <td>{STAGE[s.stage] ?? s.stage}</td>
                <td>{s.urgent ? "да" : "нет"}</td>
                <td>{fmtTime(s.cutoff_at)}</td>
                <td>{STATE[s.state] ?? s.state}{s.close_reason ? ` · ${CLOSE[s.close_reason] ?? s.close_reason}` : ""}</td>
                <td className="row">
                  <button className="secondary" onClick={() => setSelected(s.search_id)}>кандидаты</button>
                  <Link to={seatLink(s.seat_id)}>место</Link>
                  {s.state === "active" && <button className="danger" onClick={() => stop.mutate(s.search_id)}>Остановить</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {detail.data && (
        <>
          <h2>Кандидаты: почему в таком порядке</h2>
          <div className="scroll">
            <table>
              <thead><tr><th>Ранг</th><th>Сотрудник</th><th>Своя команда</th><th>Выходов сверх графика</th><th>Отдых до, мин</th><th>Предупреждения</th><th>Исключён</th></tr></thead>
              <tbody>
                {detail.data.candidates.map((c) => (
                  <tr key={c.employee_id}>
                    <td>{c.rank ?? "—"}</td>
                    <td>{c.employee_id.slice(0, 8)}</td>
                    <td>{c.in_team ? "да" : "нет"}</td>
                    <td>{c.extra_shifts_in_period}</td>
                    <td>{c.rest_before_minutes ?? "—"}</td>
                    <td>{c.warnings.join(", ")}</td>
                    <td>{c.excluded_by.join(", ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
