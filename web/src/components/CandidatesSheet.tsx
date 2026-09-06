import { useQuery } from "@tanstack/react-query";
import { api, fmtTime, type Search } from "../lib/api";
import { BottomSheet } from "../lib/sheet";
import { Check } from "../lib/icons";
import { hoursOf } from "../lib/format";
import { Skeleton } from "./EmptyState";
import { CHANNEL_TEXT, OFFER_ANSWER_TEXT, label, warningLabel } from "./labels";

export interface Candidate {
  employee_id: string;
  employee_name: string | null;
  rank: number | null;
  in_team: boolean;
  excluded_by: string[];
  warnings: string[];
  extra_shifts_in_period: number;
  rest_before_minutes: number | null;
}
export interface Offer { offer_id: string; employee_id: string; employee_name: string | null; channel: string; sent_at: string | null; answer: string | null }
interface Detail { search: Search; candidates: Candidate[]; offers: Offer[] }

const person = (name: string | null) => name ?? "сотрудник";
/** Три группы кандидатов в порядке ранга (ADR 0020): подходят, с предупреждениями, исключены. */
export function groups(list: Candidate[]): [string, Candidate[]][] {
  return [
    ["Подходят", list.filter((c) => c.rank !== null && c.warnings.length === 0)],
    ["С предупреждениями", list.filter((c) => c.rank !== null && c.warnings.length > 0)],
    ["Исключены", list.filter((c) => c.rank === null)],
  ];
}

/** Шторка кандидатов поиска: одна на «Поиски» и «Центр действий» (ADR 0021). */
export function CandidatesSheet({ search, onClose }: { search: Search | null; onClose: () => void }) {
  const detail = useQuery({
    queryKey: ["search", search?.search_id],
    queryFn: () => api.get<Detail>(`/searches/${search?.search_id}`),
    enabled: search !== null,
  });
  return (
    <BottomSheet open={search !== null} title="Кандидаты: почему в таком порядке" onClose={onClose}>
      {search && <p className="meta">{search.site_name} · {search.resource_name}{search.replaced_employee_name ? ` · заменяем: ${search.replaced_employee_name}` : ""}</p>}
      {search?.assigned_employee_name && <p className="meta"><Check /> Смену взял: <strong>{search.assigned_employee_name}</strong></p>}
      {detail.isLoading && <Skeleton count={3} />}
      {detail.data && detail.data.candidates.length === 0 && <p className="meta">Кандидатов пока нет.</p>}
      {detail.data && groups(detail.data.candidates).map(([title, list]) => list.length > 0 && (
        <section key={title}>
          <h2 className="cand-group">{title} · {list.length}</h2>
          {list.map((c) => (
            <div key={c.employee_id} className="cand">
              <span className={`rank${c.rank === null ? " muted" : ""}`}>{c.rank ?? "—"}</span>
              <div>
                <div className="person">{person(c.employee_name)}</div>
                <div className="row">
                  {search?.assigned_employee_id === c.employee_id && <span className="pill ok">взял смену</span>}
                  {c.in_team && <span className="pill">своя команда</span>}
                  {c.extra_shifts_in_period > 0 && <span className="pill">сверх графика: {c.extra_shifts_in_period}</span>}
                  {c.rest_before_minutes !== null && <span className="pill">отдых до смены {hoursOf(c.rest_before_minutes)} ч</span>}
                  {c.warnings.map((w) => <span key={w} className="pill warn">{warningLabel(w)}</span>)}
                  {c.excluded_by.map((w) => <span key={w} className="pill bad">{w === "F_REPLACED" ? "отказался от смены" : `исключён: ${warningLabel(w)}`}</span>)}
                </div>
              </div>
            </div>
          ))}
        </section>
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
  );
}
