import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type Assignable } from "../lib/api";
import { BottomSheet } from "../lib/sheet";
import { hoursOf } from "../lib/format";
import { Skeleton } from "./EmptyState";
import { warningLabel } from "./labels";

/** Кого можно назначить: администратору — всех сотрудников, командиру — состав своих команд (ADR 0016). */
export interface Person { employee_id: string; full_name: string; is_schedulable: boolean; status: string; phone?: string | null }

const GROUPS: [string, (r: Assignable) => boolean][] = [
  ["Подходят", (r) => r.eligible && r.warnings.length === 0],
  ["С предупреждениями", (r) => r.eligible && r.warnings.length > 0],
  ["Нельзя назначить", (r) => !r.eligible],
];

/** Назначение сотрудника на место: с `seatId` каждый проверен правилами для этой смены (ADR 0022), исключённые недоступны. */
export function AssignSheet({ open, staff, seatId, busy, onClose, onSubmit }: { open: boolean; staff?: Person[]; seatId?: string; busy?: boolean; onClose: () => void; onSubmit: (employeeId: string, comment: string) => void }) {
  const [employeeId, setEmployeeId] = useState("");
  const [comment, setComment] = useState("");
  const [query, setQuery] = useState("");
  const check = useQuery({ queryKey: ["assignable", seatId], queryFn: () => api.get<Assignable[]>(`/seats/${seatId}/assignable`), enabled: open && Boolean(seatId) });
  const rows: Assignable[] | undefined = seatId
    ? check.data
    : staff?.filter((s) => s.is_schedulable && s.status === "active").map((s) => ({ employee_id: s.employee_id, full_name: s.full_name, eligible: true, excluded_by: [], warnings: [], rest_before_minutes: null }));
  const visible = (rows ?? []).filter((r) => r.full_name.toLowerCase().includes(query.toLowerCase()));
  const chosen = visible.find((r) => r.employee_id === employeeId);
  return (
    <BottomSheet open={open} title="Назначить сотрудника" onClose={onClose}>
      {!rows && <Skeleton count={3} />}
      {rows && (
        <>
          <input placeholder="Поиск по имени" value={query} onChange={(e) => setQuery(e.target.value)} style={{ width: "100%", marginBottom: 8 }} />
          <div className="assignable">
            {GROUPS.map(([title, test]) => {
              const list = visible.filter(test);
              if (list.length === 0) return null;
              return (
                <section key={title}>
                  <h2 className="cand-group">{title} · {list.length}</h2>
                  {list.map((r) => (
                    <button key={r.employee_id} type="button" className={`person-row${r.employee_id === employeeId ? " active" : ""}`} disabled={!r.eligible} aria-pressed={r.employee_id === employeeId} onClick={() => setEmployeeId(r.employee_id)}>
                      <span className="name">{r.full_name}</span>
                      <span className="row">
                        {r.rest_before_minutes !== null && <span className="pill">отдых {hoursOf(r.rest_before_minutes)} ч</span>}
                        {r.warnings.map((w) => <span key={w} className="pill warn">{warningLabel(w)}</span>)}
                        {r.excluded_by.map((w) => <span key={w} className="pill bad">{w === "F_REPLACED" ? "отказался от смены" : warningLabel(w)}</span>)}
                      </span>
                    </button>
                  ))}
                </section>
              );
            })}
            {visible.length === 0 && <p className="meta">Никого не найдено.</p>}
          </div>
        </>
      )}
      <label style={{ marginTop: 8 }}>
        Комментарий{chosen && chosen.warnings.length > 0 ? " (обязателен при предупреждениях)" : ", если нужно"}
        <input value={comment} onChange={(e) => setComment(e.target.value)} />
      </label>
      <button className="lg block" style={{ marginTop: 12 }} disabled={!chosen || busy || (chosen.warnings.length > 0 && !comment.trim())} onClick={() => onSubmit(employeeId, comment)}>
        Назначить
      </button>
    </BottomSheet>
  );
}
