// Тонкий клиент API: Bearer из OIDC, единый формат ошибок docs/shifts/errors.md, base_version_no в теле операций с местом.
import { accessToken, login } from "./auth";

const base = import.meta.env.VITE_API_BASE ?? "/api/v1";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

export type Transport = <T>(method: string, path: string, body?: unknown, raw?: boolean) => Promise<T>;
let transport: Transport | null = null;
/** Только для dev-превью экранов (src/dev): подмена сети фикстурами; в production-сборке не вызывается. */
export function installTransport(fake: Transport | null): void {
  transport = fake;
}

async function request<T>(method: string, path: string, body?: unknown, raw = false): Promise<T> {
  if (transport) return transport<T>(method, path, body, raw);
  const token = await accessToken();
  if (!token) {
    await login();
    throw new ApiError(401, "TOKEN_INVALID", "нужен вход");
  }
  const response = await fetch(`${base}${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}`, ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  // 401 при живом токене — сервер его не принял (например, нет claim): показываем ошибку, а не ходим по кругу в Keycloak
  if (!response.ok) {
    let payload: { error?: { code?: string; message?: string; details?: Record<string, unknown> } } = {};
    try {
      payload = await response.json();
    } catch {
      /* тело не JSON */
    }
    throw new ApiError(response.status, payload.error?.code ?? "INTERNAL", payload.error?.message ?? response.statusText, payload.error?.details ?? {});
  }
  if (raw) {
    return (await response.blob()) as unknown as T;
  }
  return (await response.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  del: <T>(path: string) => request<T>("DELETE", path),
  blob: (path: string) => request<Blob>("GET", path, undefined, true),
};

export type Role = "owner" | "admin" | "commander" | "guard";
export type SeatStatus = "planned" | "confirmed" | "open" | "searching" | "escalated" | "completed" | "no_show" | "cancelled";

export interface Me {
  employee_id: string;
  organization_id: string;
  organization_slug: string;
  organization_name: string;
  organization_timezone: string;
  full_name: string;
  role: Role;
  is_schedulable: boolean;
  status: string;
  login: string | null;
  channels: { kind: string; address: string; priority: number; is_active: boolean }[];
}

export interface Version {
  version_no: number;
  status: SeatStatus;
  employee_id: string | null;
  source: string;
  reason_code: string | null;
  comment: string | null;
  rule_warnings: string[];
  effective_from: string | null;
  created_at: string;
  actor_employee_id: string | null;
  employee_name: string | null; // ADR 0016: имя рядом с идентификатором, null — скрыт или отсутствует
  actor_name: string | null;
}

export interface Seat {
  seat_id: string;
  position: number;
  warnings: string[];
  duty: {
    duty_id: string;
    site_id: string;
    site_name: string;
    timezone: string;
    resource_id: string;
    resource_name: string;
    resource_kind: string;
    window_code: string;
    starts_at: string;
    ends_at: string;
    paid_minutes: number;
    status: string;
    required_headcount: number;
  };
  version: Version;
  replacement: boolean;
  absence: { reason_code: string; comment: string | null; reported_at: string } | null; // только в GET /seats/mine: отказ вызывающего, пока место свободно (ADR 0015)
  replaced_employee_name: string | null; // кого заменяют на этом месте; null — никого или сотрудник вернулся сам
  history?: Version[];
}

export interface Search {
  search_id: string;
  seat_id: string;
  state: string;
  stage: string;
  urgent: boolean;
  opened_at: string;
  cutoff_at: string;
  closed_at: string | null;
  close_reason: string | null;
  // ADR 0017: сводка места; null в ответе остановки поиска
  site_name: string | null;
  resource_name: string | null;
  window_code: string | null;
  starts_at: string | null;
  ends_at: string | null;
  timezone: string | null;
  replaced_employee_name: string | null;
  candidates_total: number;
  assigned_employee_id: string | null; // ADR 0018: кто взял смену у закрытого поиска
  assigned_employee_name: string | null;
  candidates_eligible: number; // ADR 0020: подходят / с предупреждениями / исключены
  candidates_warned: number;
  candidates_excluded: number;
  iteration: number; // порядковый номер поиска по месту
  seat_status: SeatStatus | null;
  current_search_id: string | null; // активный поиск по месту, если это другой поиск
}

/** ADR 0022: сводка сотрудника для карточки подчинённого. */
export interface EmployeeSummary {
  employee_id: string;
  period_start: string;
  period_end: string;
  paid_minutes: number;
  norm_minutes: number | null;
  load_percent: number | null;
  extra_shifts: number;
  absences: number;
  absences_under_2h: number;
  no_shows: number;
  last_absence_at: string | null;
  next_confirmation: { seat_id: string; starts_at: string; due_at: string } | null;
  declined_open: number;
  unconfirmed_soon: number;
}
/** ADR 0022: кандидат на ручное назначение с результатом правил для этого места. */
export interface Assignable {
  employee_id: string;
  full_name: string;
  eligible: boolean;
  excluded_by: string[];
  warnings: string[];
  rest_before_minutes: number | null;
}

export interface Employee {
  employee_id: string;
  full_name: string;
  phone: string | null;
  voice_enabled: boolean;
  role: Role;
  is_schedulable: boolean;
  status: string;
  login: string | null;
  has_login: boolean;
  hired_at: string | null;
  dismissed_at: string | null;
  note: string | null;
}

export interface Notification {
  notification_id: string;
  kind: string;
  channel: string;
  template_params: Record<string, unknown>;
  status: string;
  created_at: string;
  delivered_at: string | null;
  read_at: string | null;
}


export const ROLE_LABEL: Record<Role, string> = { owner: "владелец", admin: "администратор", commander: "командир", guard: "охранник" };

export function fmtTime(iso: string): string {
  return new Date(iso).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}
