// Фикстуры рабочих столов (командир, администратор, владелец) для превью без входа — только dev.
import type { Employee, Me, Search, Seat } from "../lib/api";
import { me as guard, mine, open } from "./fixtures";

const ids = (n: number) => `bbbbbbbb-0000-4000-8000-${String(n).padStart(12, "0")}`;

export const roles: Record<"commander" | "admin" | "owner", Me> = {
  commander: { ...guard, employee_id: ids(1), full_name: "Пётр Командиров", role: "commander", is_schedulable: true, login: "commander" },
  admin: { ...guard, employee_id: ids(2), full_name: "Анна Администратова", role: "admin", is_schedulable: false, login: "admin" },
  owner: { ...guard, employee_id: ids(3), full_name: "Олег Владельцев", role: "owner", is_schedulable: false, login: "owner" },
};

export const employees: Employee[] = [
  { employee_id: ids(3), full_name: "Олег Владельцев", phone: null, voice_enabled: false, role: "owner", is_schedulable: false, status: "active", login: "owner", has_login: true, hired_at: "2024-01-10", dismissed_at: null, note: null },
  { employee_id: ids(2), full_name: "Анна Администратова", phone: "+79000000002", voice_enabled: false, role: "admin", is_schedulable: false, status: "active", login: "admin", has_login: true, hired_at: "2024-02-01", dismissed_at: null, note: null },
  { employee_id: ids(1), full_name: "Пётр Командиров", phone: "+79000000001", voice_enabled: true, role: "commander", is_schedulable: true, status: "active", login: "commander", has_login: true, hired_at: "2024-03-15", dismissed_at: null, note: null },
  { employee_id: guard.employee_id, full_name: "Игорь Смирнов", phone: "+79001000001", voice_enabled: true, role: "guard", is_schedulable: true, status: "active", login: "guard1", has_login: true, hired_at: "2025-05-05", dismissed_at: null, note: "старший смены" },
  { employee_id: ids(11), full_name: "Сергей Петров", phone: "+79001000002", voice_enabled: true, role: "guard", is_schedulable: true, status: "active", login: "guard2", has_login: true, hired_at: "2025-06-01", dismissed_at: null, note: null },
  { employee_id: ids(12), full_name: "Алексей Кузнецов", phone: "+79001000003", voice_enabled: false, role: "guard", is_schedulable: true, status: "on_leave", login: "guard3", has_login: true, hired_at: "2025-06-20", dismissed_at: null, note: "отпуск до 20.09" },
  { employee_id: ids(13), full_name: "Николай Орлов", phone: null, voice_enabled: false, role: "guard", is_schedulable: true, status: "active", login: null, has_login: false, hired_at: "2026-09-01", dismissed_at: null, note: "логин ещё не выдан" },
];

export const sites = [
  { site_id: "s1", name: "ТЦ «Заря»", address: "ул. Ленина, 10", timezone: "Europe/Moscow", is_active: true },
  { site_id: "s2", name: "Склад «Север»", address: "Промзона, 3", timezone: "Europe/Moscow", is_active: true },
];
export const resources = [
  { resource_id: "r1", site_id: "s1", kind: "post", name: "Пост 1, главный вход", headcount: 1, is_active: true, team_id: "t1" },
  { resource_id: "r2", site_id: "s2", kind: "post", name: "Пост 2, КПП", headcount: 1, is_active: true, team_id: "t1" },
  { resource_id: "r3", site_id: "s1", kind: "vehicle", name: "Экипаж ГБР-1", headcount: 2, is_active: true, team_id: null },
];
export const windows = [
  { window_id: "w1", code: "D", starts_local: "08:00:00", duration_minutes: 720, paid_minutes: 660 },
  { window_id: "w2", code: "N", starts_local: "20:00:00", duration_minutes: 720, paid_minutes: 660 },
];
export const templates = [{ template_id: "tpl1", name: "2/2 день-ночь", cycle: ["D", "N", "-", "-"], is_active: true }];
export const catalogWindows = [
  { window_id: "w1", resource_id: "r1", resource_name: "Пост 1, главный вход", site_name: "ТЦ «Заря»", code: "D", starts_local: "08:00:00", duration_minutes: 720, paid_minutes: 660 },
  { window_id: "w2", resource_id: "r1", resource_name: "Пост 1, главный вход", site_name: "ТЦ «Заря»", code: "N", starts_local: "20:00:00", duration_minutes: 720, paid_minutes: 660 },
  { window_id: "w3", resource_id: "r2", resource_name: "Пост 2, КПП", site_name: "Склад «Восток»", code: "S24", starts_local: "09:00:00", duration_minutes: 1440, paid_minutes: 1320 },
];
const EXCEPTIONS: Record<string, { code: string | null; comment: string | null }> = {};
/** План назначения: цикл шаблона плюс правки, наложенные в этой сессии превью (ADR 0024). */
export function planFor(assignmentId: string, from: string, to: string) {
  const assignment = assignments.find((a) => a.assignment_id === assignmentId) ?? assignments[0];
  const template = templates.find((t) => t.template_id === assignment.template_id) ?? templates[0];
  const dayMs = 86400000;
  const start = Date.parse(`${from}T00:00:00Z`);
  const anchor = Date.parse(`${assignment.anchor_date}T00:00:00Z`);
  const days = Math.round((Date.parse(`${to}T00:00:00Z`) - start) / dayMs);
  return Array.from({ length: days + 1 }, (_, i) => {
    const at = start + i * dayMs;
    const key = new Date(at).toISOString().slice(0, 10);
    const index = ((Math.round((at - anchor) / dayMs) % template.cycle.length) + template.cycle.length) % template.cycle.length;
    const edit = EXCEPTIONS[`${assignmentId}:${key}`];
    const token = edit ? edit.code : template.cycle[index] === "-" ? null : template.cycle[index];
    const window = catalogWindows.find((w) => w.code === token && w.resource_id === assignment.resource_id);
    return {
      day: key,
      window_code: token,
      source: edit ? "exception" : "cycle",
      starts_at: window ? `${key}T${window.starts_local}Z` : null,
      ends_at: window ? new Date(at + window.duration_minutes * 60000).toISOString() : null,
      duty_id: token && i < 8 ? `duty-${key}` : null,
      seat_id: token && i < 8 ? `seat-${key}` : null,
      seat_status: token && i < 8 ? "planned" : null,
      comment: edit?.comment ?? null,
    };
  });
}
export function editDay(assignmentId: string, day: string, code: string | null, comment: string | null) {
  EXCEPTIONS[`${assignmentId}:${day}`] = { code, comment };
  return { day, window_code: code, duties_created: code ? 1 : 0, seats_created: code ? 1 : 0, released_seats: code ? 0 : 1 };
}
export function resetDay(assignmentId: string, day: string) {
  delete EXCEPTIONS[`${assignmentId}:${day}`];
  return { day, window_code: null, duties_created: 0, seats_created: 0, released_seats: 0 };
}
export const assignments = [
  { assignment_id: "a1", employee_id: guard.employee_id, template_id: "tpl1", resource_id: "r1", anchor_date: "2026-09-01", valid_from: "2026-09-01", valid_to: null },
  { assignment_id: "a2", employee_id: ids(11), template_id: "tpl1", resource_id: "r1", anchor_date: "2026-09-03", valid_from: "2026-09-01", valid_to: null },
];
export const teams = [{ team_id: "t1", name: "Команда А", commander_id: ids(1), is_active: true }];
export const members = [
  { employee_id: guard.employee_id, joined_at: "2025-05-05T00:00:00Z" },
  { employee_id: ids(11), joined_at: "2025-06-01T00:00:00Z" },
  { employee_id: ids(12), joined_at: "2025-06-20T00:00:00Z" },
];
export const subordinates = members.map((m) => {
  const e = employees.find((x) => x.employee_id === m.employee_id)!;
  return { employee_id: e.employee_id, full_name: e.full_name, phone: e.phone, status: e.status, is_schedulable: e.is_schedulable, team_id: "t1", team_name: "Команда А", joined_at: m.joined_at };
});
export const settings = {
  planning_horizon_days: 28,
  confirmation_enabled: true,
  confirmation_lead_hours: 18,
  confirmation_retry_hours: 3,
  confirmation_max_attempts: 3,
  confirmation_deadline_hours: 6,
  unconfirmed_action: "notify_commander",
  auto_search_enabled: true,
  search_mode: "board_only",
  search_horizon_hours: 72,
  messenger_wait_minutes: 20,
  voice_ring_seconds: 30,
  voice_attempts_per_candidate: 2,
  voice_retry_minutes: 10,
  voice_parallel_calls: 2,
  urgent_lead_hours: 6,
  urgent_parallel_calls: 3,
  escalate_before_hours: 3,
  quiet_hours_start: "22:00:00",
  quiet_hours_end: "07:00:00",
  voice_daily_budget_kopecks: null,
  attendance_auto_complete_hours: 2,
};
export const policy = {
  accounting_period: "month",
  adjacent_mode: "block",
  adjacent_gap_minutes: 0,
  rest_mode: "warn",
  min_rest_minutes: 720,
  weekly_rest_mode: "warn",
  weekly_rest_minutes: 2520,
  period_norm_mode: "warn",
  overtime_cap_mode: "warn",
  overtime_cap_minutes: 7200,
};
export const duties: Seat[] = [...mine, ...open];
export const searches: Search[] = open.filter((s) => s.replacement).map((s, i) => ({
  search_id: `srch-${i}`, seat_id: s.seat_id, state: "active", stage: "board", urgent: i === 0, opened_at: new Date(Date.now() - 3600000 * (i + 1)).toISOString(), cutoff_at: new Date(new Date(s.duty.starts_at).getTime() - 3 * 3600000).toISOString(), closed_at: null, close_reason: null,
  site_name: s.duty.site_name, resource_name: s.duty.resource_name, window_code: s.duty.window_code, starts_at: s.duty.starts_at, ends_at: s.duty.ends_at, timezone: s.duty.timezone,
  replaced_employee_name: i === 1 ? "Сергей Смирнов" : "Алексей Кузнецов", candidates_total: 3, assigned_employee_id: null, assigned_employee_name: null,
  candidates_eligible: 1, candidates_warned: 1, candidates_excluded: 1, iteration: i === 0 ? 2 : 1, seat_status: "searching" as const, current_search_id: null,
}));
const nameOf = (id: string) => employees.find((e) => e.employee_id === id)?.full_name ?? null;
export const searchDetail = (id: string) => ({
  search: searches.find((s) => s.search_id === id) ?? searches[0],
  candidates: [
    { employee_id: ids(11), employee_name: nameOf(ids(11)), rank: 1, in_team: true, excluded_by: [], warnings: [], extra_shifts_in_period: 0, rest_before_minutes: 1440 },
    { employee_id: guard.employee_id, employee_name: nameOf(guard.employee_id), rank: 2, in_team: true, excluded_by: [], warnings: ["R_REST"], extra_shifts_in_period: 1, rest_before_minutes: 600 },
    { employee_id: ids(12), employee_name: nameOf(ids(12)), rank: null, in_team: true, excluded_by: ["F_REPLACED"], warnings: [], extra_shifts_in_period: 0, rest_before_minutes: null },
  ],
  offers: [],
});
/** ADR 0022: сводка сотрудника и проверка назначения для превью. */
export const summaryOf = (id: string) => ({
  employee_id: id, period_start: "2026-09-01", period_end: "2026-10-01", paid_minutes: id === guard.employee_id ? 5280 : 9600, norm_minutes: 10560,
  load_percent: id === guard.employee_id ? 50 : 91, extra_shifts: id === guard.employee_id ? 1 : 0, absences: id === ids(12) ? 2 : 0, absences_under_2h: id === ids(12) ? 1 : 0,
  no_shows: 0, last_absence_at: id === ids(12) ? new Date(Date.now() - 5 * 86400000).toISOString() : null,
  next_confirmation: id === guard.employee_id ? { seat_id: mine[1]?.seat_id ?? "x", starts_at: mine[1]?.duty.starts_at ?? new Date().toISOString(), due_at: new Date(new Date(mine[1]?.duty.starts_at ?? Date.now()).getTime() - 6 * 3600000).toISOString() } : null,
  declined_open: id === ids(12) ? 1 : 0, unconfirmed_soon: id === guard.employee_id ? 1 : 0,
});
export const assignableFor = () => employees.filter((e) => e.is_schedulable && e.role === "guard").map((e, i) => ({
  employee_id: e.employee_id, full_name: e.full_name, eligible: i !== 2, excluded_by: i === 2 ? ["F_OVERLAP"] : [], warnings: i === 1 ? ["R_REST"] : [], rest_before_minutes: i === 0 ? 1440 : i === 1 ? 600 : null,
}));
export const reports = {
  staffing: [
    { date: "2026-09-06", resource_id: "r1", site_name: "ТЦ «Заря»", resource_name: "Пост 1, главный вход", total: 2, staffed: 2, open: 0, completed: 0, no_show: 0, replaced: 0 },
    { date: "2026-09-07", resource_id: "r1", site_name: "ТЦ «Заря»", resource_name: "Пост 1, главный вход", total: 2, staffed: 1, open: 1, completed: 0, no_show: 0, replaced: 1 },
    { date: "2026-09-08", resource_id: "r2", site_name: "Склад «Север»", resource_name: "Пост 2, КПП", total: 2, staffed: 2, open: 0, completed: 0, no_show: 0, replaced: 0 },
  ],
  absences: [{ employee_id: ids(12), employee_name: nameOf(ids(12)), absences: 2, under_2h: 0, "2h_12h": 1, over_12h: 1, reasons: { sick: 2 }, no_show: 0 }],
  searches: { total: 7, filled: 5, escalated: 1, cancelled: 1, active: 2, median_fill_seconds: 5400, p90_fill_seconds: 14400, urgent_median_fill_seconds: 2700, calls: 0, cost_kopecks: 0 },
  hours: [
    { employee_id: guard.employee_id, employee_name: nameOf(guard.employee_id), shifts: 8, paid_minutes: 5280, night_minutes: 1920, norm_minutes: 10560, extra_shifts: 1, delta_minutes: -5280 },
    { employee_id: ids(11), employee_name: nameOf(ids(11)), shifts: 7, paid_minutes: 4620, night_minutes: 1440, norm_minutes: 10560, extra_shifts: 0, delta_minutes: -5940 },
  ],
};
