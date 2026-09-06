import type { SeatStatus } from "../lib/api";

export const STATUS_TEXT: Record<SeatStatus, string> = {
  planned: "Ждём подтверждения",
  confirmed: "Подтверждена",
  open: "Свободно",
  searching: "Ищем замену",
  escalated: "Нужен командир",
  completed: "Отработана",
  no_show: "Неявка",
  cancelled: "Отменена",
};
/** Короткие формы для ячеек календаря и счётчиков — тот же словарь, что STATUS_TEXT (ADR 0021, глоссарий). */
export const STATUS_SHORT: Record<SeatStatus, string> = {
  planned: "не подтв.",
  confirmed: "подтв.",
  open: "свободно",
  searching: "поиск",
  escalated: "командир",
  completed: "отработана",
  no_show: "неявка",
  cancelled: "отменена",
};
export const REPLACEMENT_MARK = "замена коллеги"; // признак свободного места, у которого был сотрудник; не статус
export const NEED_REPLACEMENT_SHORT = "замена"; // сумма open + searching + escalated + no_show в календаре команды
export const STATUS_TONE: Record<SeatStatus, "ok" | "warn" | "bad" | "brand" | ""> = {
  planned: "brand",
  confirmed: "ok",
  open: "warn",
  searching: "warn",
  escalated: "bad",
  completed: "",
  no_show: "bad",
  cancelled: "",
};
export const WARNING_TEXT: Record<string, string> = {
  R_ADJACENT: "смежная смена",
  R_REST: "отдых меньше нормы",
  R_WEEKLY_REST: "недельный отдых",
  R_PERIOD_NORM: "выше нормы периода",
  R_OVERTIME_CAP: "переработка",
  F_STATUS: "статус сотрудника",
  F_CLEARANCE: "нет допуска",
  F_OVERLAP: "пересечение смен",
  F_REPLACED: "отказался от этой смены",
  F_UNREACHABLE: "нет связи",
};
export const REASON_TEXT: Record<string, string> = {
  sick: "Болезнь",
  family: "Семейные обстоятельства",
  transport: "Транспорт",
  other: "Другое",
  no_confirmation: "Не подтвердил смену",
  no_show_replacement: "Замена после неявки",
  on_leave: "Отпуск",
  suspended: "Отстранён",
  clearance_revoked: "Отозван допуск",
};
export const SOURCE_TEXT: Record<string, string> = {
  template: "по графику",
  booking: "взял с доски",
  manual: "назначил командир",
  system: "система",
  attendance: "факт выхода",
  confirmation: "ответ на подтверждение",
  offer: "ответ на предложение",
};
export const EMPLOYEE_STATUS_TEXT: Record<string, string> = { active: "работает", on_leave: "в отпуске", suspended: "отстранён", dismissed: "уволен" };
export const CHANNEL_TEXT: Record<string, string> = { inapp: "приложение", email: "почта", telegram: "Telegram", max: "MAX", voice: "звонок", fake: "тест" };
export const SEARCH_STATE_TEXT: Record<string, string> = { active: "идёт", filled: "закрыт", escalated: "эскалирован", cancelled: "остановлен" };
export const SEARCH_STAGE_TEXT: Record<string, string> = { board: "письменное оповещение", messenger: "мессенджер", voice: "обзвон", escalated: "эскалация командиру" };
export const CLOSE_REASON_TEXT: Record<string, string> = {
  booked: "взяли сами",
  accepted: "приняли предложение",
  manual: "назначил командир",
  cutoff: "вышел срок",
  exhausted: "кандидаты кончились",
  stopped: "остановлен",
  cancelled: "наряд отменён",
};
export const OFFER_ANSWER_TEXT: Record<string, string> = { yes: "выйдет", no: "не сможет", timeout: "не ответил", expired: "не ответил", accepted: "выйдет", declined: "не сможет" };
export const SEARCH_REPORT_LABEL: Record<string, string> = {
  total: "всего поисков",
  close_reasons: "чем закрыты",
  filled: "закрыто заменой",
  escalated: "эскалировано командиру",
  cancelled: "остановлено",
  active: "идут сейчас",
  median_fill_seconds: "время закрытия, медиана",
  p90_fill_seconds: "время закрытия, 90 % случаев",
  urgent_median_fill_seconds: "срочные: время закрытия, медиана",
  calls: "звонков",
  cost_kopecks: "стоимость обзвона",
};
/** Любой код перечисления словами; неизвестный — «код X», но никогда голое значение (ADR 0016). */
export function label(dict: Record<string, string>, code: string | null | undefined): string {
  if (code === null || code === undefined || code === "") return "—";
  return dict[code] ?? `код ${code}`;
}
export function durationText(seconds: number): string {
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} мин`;
  const h = Math.floor(minutes / 60);
  return minutes % 60 ? `${h} ч ${minutes % 60} мин` : `${h} ч`;
}
/** Значение сводки поисков словами: длительности, деньги, причины закрытия. */
export function formatReportValue(key: string, value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (key.endsWith("_seconds") && typeof value === "number") return durationText(value);
  if (key === "cost_kopecks" && typeof value === "number") return `${(value / 100).toFixed(2)} ₽`;
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, number>);
    return entries.length ? entries.map(([k, v]) => `${label(CLOSE_REASON_TEXT, k)}: ${v}`).join(", ") : "—";
  }
  return String(value);
}
export const KIND_TEXT: Record<string, string> = {
  confirmation: "Подтвердите смену",
  offer: "Открыта смена",
  offer_closed: "Место уже закрыто",
  seat_assigned: "Вас назначили на смену",
  escalation: "Место не закрыто автоматически",
  unconfirmed: "Сотрудник не подтвердил смену",
  schedule_conflict: "Конфликт графика",
  digest: "Сводка за день",
};
export function warningLabel(code: string): string {
  return WARNING_TEXT[code] ?? code;
}
