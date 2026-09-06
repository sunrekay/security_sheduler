import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type ApiError } from "../lib/api";
import { useToast } from "../lib/toast";
import { ErrorText } from "../lib/ui";

// Форма настроек генерируется из контракта (ADR 0020): имена, типы и границы полей — как в SettingsPatch и PolicyPatch.
type Settings = Record<string, unknown>;
type Spec = (
  | { key: string; label: string; kind: "int"; min: number; max: number; step?: number; hint?: string }
  | { key: string; label: string; kind: "time" }
  | { key: string; label: string; kind: "bool" }
  | { key: string; label: string; kind: "enum"; options: [string, string][] }
) & { when?: (draft: Settings) => boolean; note?: string };

const withMessenger = (d: Settings) => d.search_mode !== "board_only"; // каналы подключаются позже: поля не показываем
const withVoice = (d: Settings) => d.search_mode === "full";

const MODES: [string, string][] = [["block", "блокировать"], ["warn", "предупреждать"], ["off", "выключено"]];
const SETTINGS: Spec[] = [
  { key: "planning_horizon_days", label: "Горизонт планирования, дней", kind: "int", min: 7, max: 90 },
  { key: "confirmation_enabled", label: "Спрашивать подтверждение перед сменой", kind: "bool" },
  { key: "confirmation_lead_hours", label: "Запрос подтверждения за, часов", kind: "int", min: 2, max: 72 },
  { key: "confirmation_retry_hours", label: "Повтор запроса через, часов", kind: "int", min: 1, max: 24 },
  { key: "confirmation_max_attempts", label: "Попыток подтверждения", kind: "int", min: 1, max: 5 },
  { key: "confirmation_deadline_hours", label: "Дедлайн подтверждения за, часов", kind: "int", min: 1, max: 48 },
  { key: "unconfirmed_action", label: "Если не подтвердил", kind: "enum", options: [["notify_commander", "сообщить командиру"], ["open_seat", "открыть место"]] },
  { key: "auto_search_enabled", label: "Открывать поиск замены автоматически", kind: "bool" },
  { key: "search_mode", label: "Режим поиска", kind: "enum", options: [["board_only", "письменное оповещение"], ["messenger", "мессенджер (подключается позже)"], ["full", "мессенджер и обзвон (подключаются позже)"]], note: "Мессенджеры и обзвон подключаются позже; их настройки появятся после включения режима." },
  { key: "search_horizon_hours", label: "Открывать поиск за, часов", kind: "int", min: 6, max: 336 },
  { key: "urgent_lead_hours", label: "Срочный режим, если до смены меньше, часов", kind: "int", min: 1, max: 24 },
  { key: "escalate_before_hours", label: "Эскалация командиру за, часов", kind: "int", min: 1, max: 24 },
  { key: "quiet_hours_start", label: "Тихие часы с", kind: "time" },
  { key: "quiet_hours_end", label: "Тихие часы по", kind: "time" },
  { key: "attendance_auto_complete_hours", label: "Автозавершение смены через, часов", kind: "int", min: 1, max: 168, hint: "пусто — не завершать автоматически" },
  { key: "messenger_wait_minutes", label: "Ждать ответ в мессенджере, минут", kind: "int", min: 1, max: 180, when: withMessenger },
  { key: "voice_ring_seconds", label: "Длительность звонка, секунд", kind: "int", min: 15, max: 60, when: withVoice },
  { key: "voice_attempts_per_candidate", label: "Попыток дозвона", kind: "int", min: 1, max: 3, when: withVoice },
  { key: "voice_retry_minutes", label: "Повтор звонка через, минут", kind: "int", min: 1, max: 120, when: withVoice },
  { key: "voice_parallel_calls", label: "Параллельных звонков", kind: "int", min: 1, max: 5, when: withVoice },
  { key: "urgent_parallel_calls", label: "Параллельных звонков в срочном режиме", kind: "int", min: 1, max: 5, when: withVoice },
];
const POLICY: Spec[] = [
  { key: "accounting_period", label: "Учётный период", kind: "enum", options: [["month", "месяц"], ["quarter", "квартал"], ["year", "год"]] },
  { key: "adjacent_mode", label: "Смежные смены", kind: "enum", options: MODES },
  { key: "adjacent_gap_minutes", label: "Зазор между смежными сменами, минут", kind: "int", min: 0, max: 180, step: 5 },
  { key: "rest_mode", label: "Междусменный отдых", kind: "enum", options: MODES },
  { key: "min_rest_minutes", label: "Минимум отдыха, минут", kind: "int", min: 60, max: 1440, step: 30 },
  { key: "weekly_rest_mode", label: "Еженедельный отдых", kind: "enum", options: MODES },
  { key: "weekly_rest_minutes", label: "Еженедельный отдых, минут", kind: "int", min: 1440, max: 4320, step: 60 },
  { key: "period_norm_mode", label: "Норма часов за период", kind: "enum", options: MODES },
  { key: "overtime_cap_mode", label: "Потолок переработки", kind: "enum", options: MODES },
  { key: "overtime_cap_minutes", label: "Переработка в год, минут", kind: "int", min: 0, max: 14400, step: 60 },
];

// Путь API стоит строкой в самом вызове, а не приезжает пропом: иначе сторож контракта его не видит (I23).
function Editor({ name, load, saveChanges, specs, title }: { name: string; load: () => Promise<Settings>; saveChanges: (body: Settings) => Promise<unknown>; specs: Spec[]; title: string }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const data = useQuery({ queryKey: [name], queryFn: load });
  const [draft, setDraft] = useState<Settings | null>(null);
  useEffect(() => { if (data.data) setDraft(data.data); }, [data.data]);
  const changed = useMemo(() => {
    if (!draft || !data.data) return {};
    const body: Settings = {};
    for (const s of specs) if (draft[s.key] !== data.data[s.key]) body[s.key] = draft[s.key];
    return body;
  }, [draft, data.data, specs]);
  const dirty = Object.keys(changed).length > 0;
  const save = useMutation({
    mutationFn: () => saveChanges(changed),
    onSuccess: () => { toast("ok", "Сохранено"); queryClient.invalidateQueries({ queryKey: [name] }); },
    onError: (e: ApiError) => toast("bad", e.message),
  });
  const set = (key: string, value: unknown) => setDraft({ ...(draft ?? {}), [key]: value });
  if (!draft) return <div className="card"><strong>{title}</strong><p className="meta">{data.error ? "Не удалось загрузить настройки." : "Загружаем…"}</p><ErrorText error={data.error} /></div>;
  return (
    <form className="card grid" onSubmit={(e) => { e.preventDefault(); if (dirty) save.mutate(); }}>
      <strong>{title}</strong>
      {specs.filter((s) => !s.when || s.when(draft)).map((s) => {
        const value = draft[s.key];
        if (s.kind === "bool") {
          return (
            <label key={s.key} className="check">
              <input type="checkbox" checked={Boolean(value)} onChange={(e) => set(s.key, e.target.checked)} /> {s.label}
            </label>
          );
        }
        if (s.kind === "enum") {
          return (
            <label key={s.key}>{s.label}
              <select value={String(value ?? s.options[0][0])} onChange={(e) => set(s.key, e.target.value)}>
                {s.options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
              </select>
              {s.note && <span className="meta">{s.note}</span>}
            </label>
          );
        }
        if (s.kind === "time") {
          return <label key={s.key}>{s.label}<input type="time" value={String(value ?? "").slice(0, 5)} onChange={(e) => set(s.key, e.target.value ? `${e.target.value}:00` : null)} /></label>;
        }
        return (
          <label key={s.key}>{s.label}
            <input
              type="number"
              inputMode="numeric"
              min={s.min}
              max={s.max}
              step={s.step ?? 1}
              placeholder={s.hint}
              value={value === null || value === undefined ? "" : String(value)}
              onChange={(e) => set(s.key, e.target.value === "" ? null : Number(e.target.value))}
            />
            {s.hint && <span className="meta">{s.hint}</span>}
          </label>
        );
      })}
      <ErrorText error={data.error} />
      <button type="submit" disabled={!dirty || save.isPending}>{dirty ? "Сохранить" : "Изменений нет"}</button>
    </form>
  );
}

export default function SettingsPage() {
  return (
    <>
      <h1>Настройки организации</h1>
      <div className="grid two">
        <Editor
          name="settings"
          load={() => api.get<Settings>("/organization/settings")}
          saveChanges={(body) => api.put("/organization/settings", body)}
          specs={SETTINGS}
          title="Сроки и этапы"
        />
        <Editor
          name="labor-policy"
          load={() => api.get<Settings>("/organization/labor-policy")}
          saveChanges={(body) => api.put("/organization/labor-policy", body)}
          specs={POLICY}
          title="Трудовые правила"
        />
      </div>
    </>
  );
}
