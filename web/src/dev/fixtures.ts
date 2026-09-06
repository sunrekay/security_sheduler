// Фикстуры для превью экранов без входа (только dev). Даты считаются от текущего момента.
import type { Me, Notification, Seat, SeatStatus } from "../lib/api";

const now = new Date();
const MSK_OFFSET_HOURS = 3; // фикстуры живут в Europe/Moscow (без перехода на летнее время)
function at(dayOffset: number, hour: number): Date {
  // календарная дата «сегодня» по Москве, час — московский
  const msk = new Date(now.getTime() + MSK_OFFSET_HOURS * 3600000);
  return new Date(Date.UTC(msk.getUTCFullYear(), msk.getUTCMonth(), msk.getUTCDate() + dayOffset, hour - MSK_OFFSET_HOURS, 0, 0, 0));
}
const ME_ID = "11111111-1111-4111-8111-111111111111";
export const me: Me = {
  employee_id: ME_ID,
  organization_id: "22222222-2222-4222-8222-222222222222",
  organization_slug: "demo",
  organization_name: "ЧОП «Демо»",
  organization_timezone: "Europe/Moscow",
  full_name: "Игорь Смирнов",
  role: "guard",
  is_schedulable: true,
  status: "active",
  login: "guard1",
  channels: [{ kind: "email", address: "igor@example.ru", priority: 1, is_active: true }],
};

let seq = 0;
function seat(dayOffset: number, code: "D" | "N", status: SeatStatus, opts: { site?: string; post?: string; warnings?: string[]; employee?: string | null; replacement?: boolean; absence?: Seat["absence"] } = {}): Seat {
  const start = at(dayOffset, code === "D" ? 8 : 20);
  const end = new Date(start.getTime() + 12 * 3600000);
  seq += 1;
  const id = `aaaaaaaa-0000-4000-8000-${String(seq).padStart(12, "0")}`;
  const built: Seat = {
    seat_id: id,
    position: 1,
    warnings: opts.warnings ?? [],
    replacement: opts.replacement ?? false,
    absence: opts.absence ?? null,
    replaced_employee_name: opts.replacement ? "Сергей Смирнов" : null,
    duty: {
      duty_id: `d-${id}`,
      site_id: "s1",
      site_name: opts.site ?? "ТЦ «Заря»",
      timezone: "Europe/Moscow",
      resource_id: "r1",
      resource_name: opts.post ?? "Пост 1, главный вход",
      resource_kind: "post",
      window_code: code,
      starts_at: start.toISOString(),
      ends_at: end.toISOString(),
      paid_minutes: 660,
      status: "planned",
      required_headcount: 1,
    },
    version: {
      version_no: 1,
      status,
      employee_id: opts.employee === undefined ? (status === "open" || status === "searching" ? null : ME_ID) : opts.employee,
      source: status === "open" ? "system" : "template",
      reason_code: null,
      comment: null,
      rule_warnings: [],
      effective_from: null,
      created_at: at(-3, 10).toISOString(),
      actor_employee_id: null,
      employee_name: null,
      actor_name: null,
    },
    history: [
      { version_no: 1, status: "planned", employee_id: ME_ID, source: "template", reason_code: null, comment: null, rule_warnings: [], effective_from: null, created_at: at(-3, 10).toISOString(), actor_employee_id: null, employee_name: me.full_name, actor_name: null },
      { version_no: 2, status: "confirmed", employee_id: ME_ID, source: "confirmation", reason_code: null, comment: null, rule_warnings: [], effective_from: null, created_at: at(-1, 9).toISOString(), actor_employee_id: ME_ID, employee_name: me.full_name, actor_name: me.full_name },
    ],
  };
  built.version.employee_name = built.version.employee_id === ME_ID ? me.full_name : built.version.employee_id ? "Сергей Смирнов" : null;
  return built;
}

const hourNow = (now.getUTCHours() + MSK_OFFSET_HOURS) % 24;
const liveShift = hourNow >= 8 && hourNow < 20 ? seat(0, "D", "confirmed") : null;
export const mine: Seat[] = [
  ...(liveShift ? [liveShift] : []),
  seat(1, "N", "planned"),
  seat(2, "D", "confirmed"),
  seat(3, "D", "searching", { replacement: true, absence: { reason_code: "sick", comment: "температура", reported_at: at(-1, 8).toISOString() } }), // свой отказ: место ещё свободно (ADR 0015)
  seat(5, "N", "planned"),
  seat(6, "D", "planned"),
  seat(-2, "D", "completed"),
  seat(-4, "N", "completed"),
  seat(-6, "D", "completed"),
];
export const open: Seat[] = [
  seat(0, "N", "searching", { site: "Склад «Север»", post: "Пост 2, КПП", replacement: true }),
  seat(1, "D", "open", { site: "ТЦ «Заря»", post: "Пост 1, главный вход", warnings: ["R_REST"] }),
  seat(3, "N", "searching", { site: "Бизнес-центр «Орбита»", post: "Экипаж ГБР-1", replacement: true }),
  seat(4, "D", "searching", { site: "ТЦ «Заря»", post: "Пост 1, главный вход", replacement: true }),
  seat(8, "D", "open", { site: "Склад «Север»", post: "Пост 2, КПП" }),
];
const dateOf = (s: Seat) => new Date(s.duty.starts_at).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", timeZone: "Europe/Moscow" });
const timeOf = (s: Seat) => new Date(s.duty.starts_at).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Moscow" });
export const notifications: Notification[] = [
  {
    notification_id: "n1",
    kind: "confirmation",
    channel: "inapp",
    template_params: { seat_id: mine[liveShift ? 1 : 0].seat_id, site_name: "ТЦ «Заря»", resource_name: "Пост 1", duty_date_local: dateOf(mine[liveShift ? 1 : 0]), starts_local: timeOf(mine[liveShift ? 1 : 0]) },
    status: "sent",
    created_at: new Date(now.getTime() - 25 * 60000).toISOString(),
    delivered_at: null,
    read_at: null,
  },
  {
    notification_id: "n2",
    kind: "offer",
    channel: "inapp",
    template_params: { seat_id: open[0].seat_id, site_name: "Склад «Север»", resource_name: "Пост 2, КПП", duty_date_local: dateOf(open[0]), starts_local: timeOf(open[0]), duration_hours: "12" },
    status: "sent",
    created_at: new Date(now.getTime() - 3 * 3600000).toISOString(),
    delivered_at: null,
    read_at: null,
  },
  {
    notification_id: "n3",
    kind: "seat_assigned",
    channel: "inapp",
    template_params: { seat_id: mine[2].seat_id, site_name: "ТЦ «Заря»", resource_name: "Пост 1", duty_date_local: dateOf(mine[2]), starts_local: timeOf(mine[2]) },
    status: "sent",
    created_at: new Date(now.getTime() - 26 * 3600000).toISOString(),
    delivered_at: null,
    read_at: new Date(now.getTime() - 20 * 3600000).toISOString(),
  },
];
