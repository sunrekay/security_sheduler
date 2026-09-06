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
