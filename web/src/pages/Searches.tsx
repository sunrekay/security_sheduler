import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, fmtTime, type ApiError, type Search } from "../lib/api";
import { useCabinet } from "../lib/cabinet";
import { useToast } from "../lib/toast";
import { ErrorText } from "../lib/ui";
import { dayLabel, span } from "../lib/format";
import { Check, Clock, Pin, Search as SearchIcon, User } from "../lib/icons";
import { EmptyState, Skeleton } from "../components/EmptyState";
import { CandidatesSheet } from "../components/CandidatesSheet";
import { CLOSE_REASON_TEXT, SEARCH_STAGE_TEXT, SEARCH_STATE_TEXT, durationText, label } from "../components/labels";

// ADR 0017: фишки вместо системного списка, карточки вместо таблицы, кандидаты в шторке.
const FILTERS: [string, string][] = [
  ["active", "Идут"],
  ["escalated", "Эскалированные"],
  ["filled", "Закрытые"],
  ["cancelled", "Остановленные"],
  ["", "Все"],
];
const STATE_TONE: Record<string, string> = { active: "brand", filled: "ok", escalated: "bad", cancelled: "" };

/** Сколько осталось до срока поиска или чем он закрылся. */
function outcome(s: Search, now: number): { text: string; tone: string } | null {
  if (s.state === "escalated") return { text: `передан командиру${s.closed_at ? ` ${fmtTime(s.closed_at)}` : ""}`, tone: "bad" };
  if (s.state !== "active") {
    if (s.close_reason) return { text: label(CLOSE_REASON_TEXT, s.close_reason), tone: s.state === "filled" ? "ok" : "" };
    return null;
  }
  const left = new Date(s.cutoff_at).getTime() - now;
  if (left <= 0) return { text: "срок вышел", tone: "bad" };
  return { text: `до срока ${durationText(left / 1000)}`, tone: left < 2 * 3600000 ? "warn" : "" };
}

export default function Searches() {
  const [state, setState] = useState("active");
  const [selected, setSelected] = useState<Search | null>(null);
  const { seatLink } = useCabinet();
  const toast = useToast();
  const queryClient = useQueryClient();
  const all = useQuery({ queryKey: ["searches"], queryFn: () => api.get<Search[]>("/searches?limit=100") });
  const refresh = () => { queryClient.invalidateQueries({ queryKey: ["searches"] }); queryClient.invalidateQueries({ queryKey: ["duties"] }); };
  const stop = useMutation({ mutationFn: (id: string) => api.post(`/searches/${id}/stop`), onSuccess: refresh, onError: (e: ApiError) => toast("bad", e.message) });
  const restart = useMutation({ // ADR 0021: повторный поиск из эскалации
    mutationFn: (s: Search) => api.post(`/seats/${s.seat_id}/search`),
    onSuccess: () => { toast("ok", "Поиск запущен заново"); refresh(); },
    onError: (e: ApiError) => toast("bad", e.message),
  });
  const counts = useMemo(() => {
    const c: Record<string, number> = { "": all.data?.length ?? 0 };
    for (const s of all.data ?? []) c[s.state] = (c[s.state] ?? 0) + 1;
    return c;
  }, [all.data]);
  const items = useMemo(() => (all.data ?? []).filter((s) => !state || s.state === state), [all.data, state]);
  const now = Date.now();
  return (
    <>
      <h1 style={{ marginBottom: 6 }}>Поиски замены</h1>
      <p className="meta">Открытые места, по которым идёт или шёл поиск: кого заменяем, на каком этапе и сколько осталось до срока.</p>
      <div className="chips" role="tablist" aria-label="Состояние поиска">
        {FILTERS.map(([value, title]) => (
          <button key={value} type="button" role="tab" aria-selected={state === value} className={`chip${state === value ? " active" : ""}`} onClick={() => setState(value)}>
            {title} · {all.isLoading ? "…" : counts[value] ?? 0}
          </button>
        ))}
      </div>
      <ErrorText error={all.error ?? stop.error ?? restart.error} />
      {all.isLoading && <Skeleton count={3} />}
      {all.data && items.length === 0 && (
        <EmptyState title={state === "active" ? "Сейчас никого не ищем" : "Поисков нет"} text="Поиск открывается сам, когда сотрудник отказывается от смены или не выходит." />
      )}
      {items.map((s) => {
        const result = outcome(s, now);
        const restartable = s.state === "escalated" && !s.current_search_id && s.seat_status === "escalated";
        return (
          <article key={s.search_id} className="card search fade-in">
            <div className="between">
              <strong>{s.site_name ? `${s.site_name} · ${s.resource_name}` : "Место"}</strong>
              <span className={`pill ${STATE_TONE[s.state] ?? ""}`}>{label(SEARCH_STATE_TEXT, s.state)}</span>
            </div>
            {s.starts_at && s.ends_at && s.timezone && (
              <div className="line"><Clock /> {dayLabel(s.starts_at, s.timezone)}, {span(s.starts_at, s.ends_at, s.timezone)}</div>
            )}
            <div className="line"><User /> {s.replaced_employee_name ? `заменяем: ${s.replaced_employee_name}` : "пост не был закрыт графиком"}</div>
            {s.assigned_employee_name && s.state !== "active" && <div className="line"><Check /> смену взял: {s.assigned_employee_name}</div>}
            {s.state !== "active" && s.current_search_id && (
              <div className="line"><SearchIcon /> место снова свободно, идёт новый поиск <button type="button" className="ghost inline" onClick={() => setState("active")}>показать</button></div>
            )}
            <div className="row tags">
              {s.iteration > 1 && <span className="pill brand">поиск №{s.iteration} по месту</span>}
              <span className="pill">{label(SEARCH_STAGE_TEXT, s.stage)}</span>
              {s.urgent && <span className="pill accent">срочно</span>}
              {result && <span className={`pill ${result.tone}`}>{result.text}</span>}
            </div>
            <div className="row tags">
              <span className={`pill${s.candidates_eligible ? " ok" : ""}`}>подходят {s.candidates_eligible ?? 0}</span>
              <span className={`pill${s.candidates_warned ? " warn" : ""}`}>с предупреждениями {s.candidates_warned ?? 0}</span>
              <span className="pill">исключены {s.candidates_excluded ?? 0}</span>
            </div>
            <div className="meta" style={{ marginTop: 6 }}>открыт {fmtTime(s.opened_at)}{s.closed_at ? ` · закрыт ${fmtTime(s.closed_at)}` : ""}</div>
            <div className="actions">
              <button onClick={() => setSelected(s)}>Кандидаты</button>
              {restartable && <button className="secondary" onClick={() => restart.mutate(s)} disabled={restart.isPending}>Искать снова</button>}
              <Link to={seatLink(s.seat_id)} className="btn secondary"><Pin /> К месту</Link>
              {s.state === "active" && <button className="danger" onClick={() => stop.mutate(s.search_id)} disabled={stop.isPending}>Остановить</button>}
            </div>
          </article>
        );
      })}
      <CandidatesSheet search={selected} onClose={() => setSelected(null)} />
    </>
  );
}
