import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, fmtTime, type Search } from "../lib/api";
import { useCabinet } from "../lib/cabinet";
import { ErrorText } from "../lib/ui";
import { dayLabel, hoursOf, span } from "../lib/format";
import { Clock, Pin, User } from "../lib/icons";
import { BottomSheet } from "../lib/sheet";
import { EmptyState, Skeleton } from "../components/EmptyState";
import { CHANNEL_TEXT, CLOSE_REASON_TEXT, OFFER_ANSWER_TEXT, SEARCH_STAGE_TEXT, SEARCH_STATE_TEXT, durationText, label, warningLabel } from "../components/labels";

// ADR 0017: фишки вместо системного списка, карточки вместо таблицы, кандидаты в шторке.
interface Candidate {
  employee_id: string;
  employee_name: string | null;
  rank: number | null;
  in_team: boolean;
  excluded_by: string[];
  warnings: string[];
  extra_shifts_in_period: number;
  rest_before_minutes: number | null;
}
interface Offer { offer_id: string; employee_id: string; employee_name: string | null; channel: string; sent_at: string | null; answer: string | null }
interface Detail { search: Search; candidates: Candidate[]; offers: Offer[] }

const FILTERS: [string, string][] = [
  ["active", "Идут"],
  ["escalated", "Эскалированные"],
  ["filled", "Закрытые"],
  ["cancelled", "Остановленные"],
  ["", "Все"],
];
const STATE_TONE: Record<string, string> = { active: "brand", filled: "ok", escalated: "bad", cancelled: "" };
const person = (name: string | null) => name ?? "сотрудник";

/** Сколько осталось до срока поиска или чем он закрылся. */
function outcome(s: Search, now: number): { text: string; tone: string } | null {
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
  const [selected, setSelected] = useState<string | null>(null);
  const { seatLink } = useCabinet();
  const queryClient = useQueryClient();
  const all = useQuery({ queryKey: ["searches"], queryFn: () => api.get<Search[]>("/searches?limit=100") });
  const detail = useQuery({ queryKey: ["search", selected], queryFn: () => api.get<Detail>(`/searches/${selected}`), enabled: Boolean(selected) });
  const stop = useMutation({ mutationFn: (id: string) => api.post(`/searches/${id}/stop`), onSuccess: () => queryClient.invalidateQueries({ queryKey: ["searches"] }) });
  const counts = useMemo(() => {
    const c: Record<string, number> = { "": all.data?.length ?? 0 };
    for (const s of all.data ?? []) c[s.state] = (c[s.state] ?? 0) + 1;
    return c;
  }, [all.data]);
  const items = useMemo(() => (all.data ?? []).filter((s) => !state || s.state === state), [all.data, state]);
  const now = Date.now();
  const current = selected ? all.data?.find((s) => s.search_id === selected) ?? null : null;
  return (
    <>
      <h1 style={{ marginBottom: 6 }}>Поиски замены</h1>
      <p className="meta">Открытые места, по которым идёт или шёл поиск: кого заменяем, на каком этапе и сколько осталось до срока.</p>
      <div className="chips" role="tablist" aria-label="Состояние поиска">
        {FILTERS.map(([value, title]) => (
          <button key={value} type="button" role="tab" aria-selected={state === value} className={`chip${state === value ? " active" : ""}`} onClick={() => setState(value)}>
            {title} · {counts[value] ?? 0}
          </button>
        ))}
      </div>
      <ErrorText error={all.error ?? stop.error ?? detail.error} />
      {all.isLoading && <Skeleton count={3} />}
      {all.data && items.length === 0 && (
        <EmptyState title={state === "active" ? "Сейчас никого не ищем" : "Поисков нет"} text="Поиск открывается сам, когда сотрудник отказывается от смены или не выходит." />
      )}
      {items.map((s) => {
        const result = outcome(s, now);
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
            <div className="row tags">
              <span className="pill">{label(SEARCH_STAGE_TEXT, s.stage)}</span>
              {s.urgent && <span className="pill accent">срочно</span>}
              {result && <span className={`pill ${result.tone}`}>{result.text}</span>}
              <span className="pill">кандидатов: {s.candidates_total ?? 0}</span>
            </div>
            <div className="meta" style={{ marginTop: 6 }}>открыт {fmtTime(s.opened_at)}{s.closed_at ? ` · закрыт ${fmtTime(s.closed_at)}` : ""}</div>
            <div className="actions">
              <button onClick={() => setSelected(s.search_id)}>Кандидаты</button>
              <Link to={seatLink(s.seat_id)} className="btn secondary"><Pin /> К месту</Link>
              {s.state === "active" && <button className="danger" onClick={() => stop.mutate(s.search_id)} disabled={stop.isPending}>Остановить</button>}
            </div>
          </article>
        );
      })}
      <BottomSheet open={selected !== null} title="Кандидаты: почему в таком порядке" onClose={() => setSelected(null)}>
        {current && <p className="meta">{current.site_name} · {current.resource_name}{current.replaced_employee_name ? ` · заменяем: ${current.replaced_employee_name}` : ""}</p>}
        {detail.isLoading && <Skeleton count={3} />}
        {detail.data && detail.data.candidates.length === 0 && <p className="meta">Кандидатов пока нет.</p>}
        {detail.data?.candidates.map((c) => (
          <div key={c.employee_id} className="cand">
            <span className={`rank${c.rank === null ? " muted" : ""}`}>{c.rank ?? "—"}</span>
            <div>
              <div className="person">{person(c.employee_name)}</div>
              <div className="row">
                {c.in_team && <span className="pill">своя команда</span>}
                {c.extra_shifts_in_period > 0 && <span className="pill">сверх графика: {c.extra_shifts_in_period}</span>}
                {c.rest_before_minutes !== null && <span className="pill">отдых до смены {hoursOf(c.rest_before_minutes)} ч</span>}
                {c.warnings.map((w) => <span key={w} className="pill warn">{warningLabel(w)}</span>)}
                {c.excluded_by.map((w) => <span key={w} className="pill bad">исключён: {warningLabel(w)}</span>)}
              </div>
            </div>
          </div>
        ))}
        {detail.data && detail.data.offers.length > 0 && (
          <>
            <h2 style={{ marginTop: 14 }}>Предложения</h2>
            {detail.data.offers.map((o) => (
              <div key={o.offer_id} className="cand">
                <div>
                  <div className="person">{person(o.employee_name)}</div>
                  <div className="meta">{label(CHANNEL_TEXT, o.channel)}{o.sent_at ? ` · ${fmtTime(o.sent_at)}` : ""} · {o.answer ? label(OFFER_ANSWER_TEXT, o.answer) : "ждём ответа"}</div>
                </div>
              </div>
            ))}
          </>
        )}
      </BottomSheet>
    </>
  );
}
