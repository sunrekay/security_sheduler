// Только dev: экраны кабинета охранника на фикстурах, без Keycloak и API — для скриншотов и e2e-визуала.
import { useMemo } from "react";
import { installTransport, type Transport } from "../lib/api";
import { CabinetApp } from "../App";
import { me, mine, notifications, open } from "./fixtures";
import { assignableFor, assignments, catalogWindows, duties, editDay, employees, members, planFor, policy, reports, resetDay, resources, roles, searchDetail, searches, settings, sites, subordinates, summaryOf, teams, templates, windows } from "./desk";
import { Route, Routes, useLocation } from "react-router-dom";

const state = { mine: [...mine], open: [...open], notifications: [...notifications] };
let currentMe: typeof me = me;

const transport: Transport = async <T,>(method: string, path: string, body?: unknown): Promise<T> => {
  await new Promise((r) => setTimeout(r, 150));
  const [route] = path.split("?");
  const payload = (body ?? {}) as Record<string, unknown>;
  if (route === "/me") return currentMe as T;
  if (route === "/employees") return { items: employees, next_cursor: null } as T;
  if (/^\/employees\/[^/]+\/clearances$/.test(route)) return [] as T;
  if (/^\/employees\/[^/]+\/seats$/.test(route)) return state.mine as T;
  if (route === "/me/subordinates") return subordinates as T;
  if (route === "/sites") return sites as T;
  if (route === "/resources") return resources as T;
  if (/^\/resources\/[^/]+\/windows$/.test(route)) return windows as T;
  if (route === "/schedule-templates") return templates as T;
  if (route === "/schedule-assignments") return assignments as T;
  if (route === "/shift-windows") return catalogWindows as T;
  const planMatch = route.match(/^\/schedule-assignments\/([^/]+)\/plan$/);
  if (planMatch) {
    const params = new URLSearchParams(path.split("?")[1] ?? "");
    return planFor(planMatch[1], params.get("from") ?? "", params.get("to") ?? "") as T;
  }
  const dayMatch = route.match(/^\/schedule-assignments\/([^/]+)\/exceptions\/([^/]+)$/);
  if (dayMatch) {
    const [, assignmentId, day] = dayMatch;
    if (method === "DELETE") return resetDay(assignmentId, day) as T;
    return editDay(assignmentId, day, (payload.window_code as string | null) ?? null, (payload.comment as string | null) ?? null) as T;
  }
  if (route === "/organization/settings") return settings as T;
  if (route === "/organization/labor-policy") return policy as T;
  if (route === "/teams") return teams as T;
  if (/^\/teams\/[^/]+\/members$/.test(route)) return members as T;
  if (route === "/duties") return duties as T;
  if (route === "/searches") return searches as T;
  const sm = route.match(/^\/searches\/([^/]+)$/);
  if (sm) return searchDetail(sm[1]) as T;
  if (route === "/reports/staffing") return reports.staffing as T;
  if (route === "/reports/absences") return reports.absences as T;
  if (route === "/reports/searches") return reports.searches as T;
  if (route === "/reports/hours") return reports.hours as T;
  if (route === "/seats/mine") return state.mine as T;
  if (route === "/seats/open") return state.open.filter((s) => s.version.status === "open" || s.version.status === "searching") as T;
  if (route === "/me/notifications") return state.notifications as T;
  const summaryMatch = route.match(/^\/employees\/([^/]+)\/summary$/);
  if (summaryMatch) return summaryOf(summaryMatch[1]) as T;
  if (/^\/seats\/[^/]+\/assignable$/.test(route)) return assignableFor() as T;
  const seatMatch = route.match(/^\/seats\/([^/]+)(?:\/(confirm|decline|book))?$/);
  if (seatMatch) {
    const [, id, action] = seatMatch;
    const seat = [...state.mine, ...state.open].find((s) => s.seat_id === id);
    if (!seat) throw new Error("SEAT_NOT_FOUND");
    if (action === "confirm") { seat.version = { ...seat.version, status: "confirmed", version_no: seat.version.version_no + 1 }; return seat as T; }
    if (action === "decline") {
      seat.version = { ...seat.version, status: "searching", employee_id: null, version_no: seat.version.version_no + 1, reason_code: String(payload.reason_code ?? "other") };
      state.mine = state.mine.filter((s) => s !== seat);
      state.open.push(seat);
      return seat as T;
    }
    if (action === "book") {
      seat.version = { ...seat.version, status: "planned", employee_id: me.employee_id, source: "booking", version_no: seat.version.version_no + 1 };
      state.open = state.open.filter((s) => s !== seat);
      state.mine.push(seat);
      return seat as T;
    }
    return seat as T;
  }
  const readMatch = route.match(/^\/me\/notifications\/([^/]+)\/read$/);
  if (readMatch) {
    const n = state.notifications.find((x) => x.notification_id === readMatch[1]);
    if (n) n.read_at = new Date().toISOString();
    return { ok: true } as T;
  }
  if (route === "/me/channels/email") return { kind: "email", address: String(payload.address ?? "") } as T;
  throw new Error(`no fixture for ${method} ${path}`);
};

export default function Preview() {
  useMemo(() => installTransport(transport), []);
  const { pathname } = useLocation();
  const role = (["commander", "admin", "owner"] as const).find((r) => pathname.startsWith(`/__preview/${r}`));
  currentMe = role ? roles[role] : me;
  const cabinet = role
    ? { key: role, base: `/__preview/${role}`, title: `Кабинет: ${role}` }
    : { key: "guard" as const, base: "/__preview", title: "Кабинет охранника" };
  return (
    <Routes>
      <Route path="*" element={<CabinetApp key={cabinet.base} me={currentMe} cabinet={cabinet} />} />
    </Routes>
  );
}
