import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { ErrorText } from "../lib/ui";

type Settings = Record<string, string | number | null>;
type Field = [key: string, label: string, kind?: "mode" | "period" | "time" | "hours" | "optional"];

const SETTINGS_FIELDS: Field[] = [
  ["planning_horizon_days", "Горизонт планирования, дни"],
  ["search_horizon_hours", "Открывать поиск за, ч"],
  ["confirmation_lead_hours", "Запрос подтверждения за, ч"],
  ["confirmation_retry_hours", "Повтор запроса подтверждения, ч"],
  ["confirmation_max_attempts", "Число попыток подтверждения"],
  ["confirmation_deadline_hours", "Дедлайн подтверждения, ч"],
  ["urgent_lead_hours", "Порог срочности, ч"],
  ["escalate_before_hours", "Передать командиру за, ч"],
  ["quiet_hours_start", "Тихие часы с", "time"],
  ["quiet_hours_end", "Тихие часы по", "time"],
  ["attendance_auto_complete_hours", "Автозавершение выхода через, ч", "optional"],
];
const POLICY_FIELDS: Field[] = [
  ["adjacent_mode", "Смежные смены", "mode"],
  ["adjacent_gap_minutes", "Порог смежности, мин"],
  ["rest_mode", "Междусменный отдых", "mode"],
  ["min_rest_minutes", "Минимум отдыха, ч", "hours"],
  ["weekly_rest_mode", "Еженедельный отдых", "mode"],
  ["weekly_rest_minutes", "Еженедельный отдых, ч", "hours"],
  ["period_norm_mode", "Норма периода", "mode"],
  ["overtime_cap_mode", "Потолок переработки", "mode"],
  ["overtime_cap_minutes", "Переработка в год, ч", "hours"],
  ["accounting_period", "Учётный период", "period"],
];

function Editor({ path, fields, title }: { path: string; fields: Field[]; title: string }) {
  const queryClient = useQueryClient();
  const data = useQuery({ queryKey: [path], queryFn: () => api.get<Settings>(path) });
  const [draft, setDraft] = useState<Record<string, string>>({});
  const save = useMutation({
    mutationFn: () => {
      const body: Settings = {};
      for (const [key, , kind] of fields) {
        if (!(key in draft)) continue;
        const raw = draft[key];
        if (kind === "time" || kind === "mode" || kind === "period") body[key] = raw;
        else if (kind === "hours") body[key] = Math.round(Number(raw) * 60);
        else body[key] = raw === "" ? null : Number(raw);
      }
      return api.put<Settings>(path, body);
    },
    onSuccess: (updated) => {
      queryClient.setQueryData([path], updated);
      setDraft({});
    },
  });
  if (data.isError) return <section className="card"><strong>{title}</strong><ErrorText error={data.error} /></section>;
  if (!data.data) return <p>Загружаем настройки…</p>;
  const current = data.data;
  return (
    <form className="card grid" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <strong>{title}</strong>
      {fields.map(([key, label, kind]) => {
        const initial = kind === "hours" ? Number(current[key]) / 60 : current[key] ?? "";
        const value = draft[key] ?? initial;
        const change = (next: string) => {
          save.reset();
          const updated = { ...draft, [key]: next };
          if (next === String(initial)) delete updated[key];
          setDraft(updated);
        };
        return (
          <label key={key}>{label}
            {kind === "mode" || kind === "period" ? (
              <select disabled={save.isPending} value={value} onChange={(e) => change(e.target.value)}>
                {kind === "mode" ? (
                  <><option value="block">блокировать</option><option value="warn">предупреждать</option><option value="off">выключено</option></>
                ) : (
                  <><option value="month">месяц</option><option value="quarter">квартал</option><option value="year">год</option></>
                )}
              </select>
            ) : (
              <input type={kind === "time" ? "time" : "number"} step={kind === "hours" || kind === "time" ? "any" : 1}
                disabled={save.isPending} required={kind !== "optional"} placeholder={kind === "optional" ? "Отключено" : undefined}
                value={value} onChange={(e) => change(e.target.value)} />
            )}
          </label>
        );
      })}
      <ErrorText error={save.error} />
      <button type="submit" disabled={!Object.keys(draft).length || save.isPending}>Сохранить</button>
      {save.isSuccess && <span className="meta">Сохранено</span>}
    </form>
  );
}

export default function SettingsPage() {
  return (
    <>
      <h1>Настройки организации</h1>
      <div className="grid two">
        <Editor path="/organization/settings" fields={SETTINGS_FIELDS} title="Сроки и этапы" />
        <Editor path="/organization/labor-policy" fields={POLICY_FIELDS} title="Трудовые правила" />
      </div>
    </>
  );
}
