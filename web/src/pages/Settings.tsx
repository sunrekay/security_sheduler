import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { ErrorText } from "../lib/ui";

type Settings = Record<string, unknown>;

const SETTINGS_FIELDS: [string, string][] = [
  ["planning_horizon_days", "Горизонт планирования, дни"],
  ["search_lead_hours", "Открывать поиск за, ч"],
  ["confirmation_lead_hours", "Запрос подтверждения за, ч"],
  ["confirmation_retry_hours", "Повтор запроса подтверждения, ч"],
  ["confirmation_deadline_hours", "Дедлайн подтверждения, ч"],
  ["board_stage_hours", "Этап доски, ч"],
  ["messenger_stage_hours", "Этап мессенджера, ч (B-3)"],
  ["voice_stage_hours", "Этап обзвона, ч (B-4)"],
  ["urgent_threshold_hours", "Порог срочности, ч"],
  ["quiet_hours_from", "Тихие часы с"],
  ["quiet_hours_to", "Тихие часы по"],
  ["auto_complete_after_hours", "Автозавершение выхода через, ч"],
];
const POLICY_FIELDS: [string, string][] = [
  ["adjacent_mode", "Смежные смены"],
  ["rest_mode", "Междусменный отдых"],
  ["min_rest_hours", "Минимум отдыха, ч"],
  ["weekly_rest_mode", "Еженедельный отдых"],
  ["weekly_rest_hours", "Еженедельный отдых, ч"],
  ["period_norm_mode", "Норма периода"],
  ["overtime_cap_mode", "Потолок переработки"],
  ["overtime_cap_hours_year", "Переработка в год, ч"],
  ["period_kind", "Учётный период"],
];

function Editor({ path, fields, title }: { path: string; fields: [string, string][]; title: string }) {
  const queryClient = useQueryClient();
  const data = useQuery({ queryKey: [path], queryFn: () => api.get<Settings>(path) });
  const [draft, setDraft] = useState<Settings>({});
  useEffect(() => { if (data.data) setDraft(data.data); }, [data.data]);
  const save = useMutation({
    mutationFn: () => {
      const body: Settings = {};
      for (const [key] of fields) if (draft[key] !== data.data?.[key]) body[key] = draft[key];
      return api.put(path, body);
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: [path] }),
  });
  return (
    <form className="card grid" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <strong>{title}</strong>
      {fields.map(([key, label]) => {
        const value = draft[key];
        if (key.endsWith("_mode")) {
          return (
            <label key={key}>{label}
              <select value={String(value ?? "warn")} onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}>
                <option value="block">блокировать</option><option value="warn">предупреждать</option><option value="off">выключено</option>
              </select>
            </label>
          );
        }
        if (key === "period_kind") {
          return (
            <label key={key}>{label}
              <select value={String(value ?? "month")} onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}>
                <option value="month">месяц</option><option value="quarter">квартал</option><option value="year">год</option>
              </select>
            </label>
          );
        }
        if (typeof value === "number") {
          return <label key={key}>{label}<input type="number" value={value} onChange={(e) => setDraft({ ...draft, [key]: Number(e.target.value) })} /></label>;
        }
        return <label key={key}>{label}<input value={String(value ?? "")} onChange={(e) => setDraft({ ...draft, [key]: e.target.value })} /></label>;
      })}
      <ErrorText error={data.error ?? save.error} />
      <button type="submit" disabled={save.isPending}>Сохранить</button>
      {save.isSuccess && <span className="meta">сохранено</span>}
    </form>
  );
}

export default function SettingsPage() {
  return (
    <>
      <h1>Настройки организации</h1>
      <div className="grid two">
        <Editor path="/settings" fields={SETTINGS_FIELDS} title="Сроки и этапы" />
        <Editor path="/settings/policy" fields={POLICY_FIELDS} title="Трудовые правила" />
      </div>
    </>
  );
}
