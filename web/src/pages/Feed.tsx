import { useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, type ApiError, type Notification, type Seat } from "../lib/api";
import { useCabinet, useOrgTz } from "../lib/cabinet";
import { useToast } from "../lib/toast";
import { relative } from "../lib/format";
import { Alert, Bell, Check, Shield, Sparkles, Users } from "../lib/icons";
import { KIND_TEXT } from "../components/labels";
import { EmptyState, Skeleton } from "../components/EmptyState";

/** Повторы одного события по одному месту (три напоминания о подтверждении) сворачиваются в одну карточку. */
function groupRepeats(list: Notification[]): { head: Notification; ids: string[]; unread: number }[] {
  const map = new Map<string, { head: Notification; ids: string[]; unread: number }>();
  for (const n of list) {
    const p = n.template_params as Record<string, string>;
    const key = `${n.kind}:${p.seat_id ?? p.search_id ?? n.notification_id}`;
    const group = map.get(key);
    if (group) { group.ids.push(n.notification_id); if (!n.read_at) group.unread += 1; }
    else map.set(key, { head: n, ids: [n.notification_id], unread: n.read_at ? 0 : 1 });
  }
  return [...map.values()];
}

const ICON: Record<string, { tone: string; el: JSX.Element }> = {
  confirmation: { tone: "", el: <Shield /> },
  offer: { tone: "ok", el: <Sparkles /> },
  offer_closed: { tone: "", el: <Check /> },
  seat_assigned: { tone: "ok", el: <Check /> },
  escalation: { tone: "bad", el: <Alert /> },
  unconfirmed: { tone: "warn", el: <Alert /> },
  schedule_conflict: { tone: "warn", el: <Users /> },
  digest: { tone: "", el: <Bell /> },
};

export default function Feed() {
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const { seatLink } = useCabinet();
  const tz = useOrgTz();
  const feed = useQuery({ queryKey: ["feed"], queryFn: () => api.get<Notification[]>("/me/notifications?limit=100") });
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["feed"] });
    queryClient.invalidateQueries({ queryKey: ["my-seats"] });
  };
  const read = useMutation({ mutationFn: (id: string) => api.post(`/me/notifications/${id}/read`), onSuccess: refresh });
  const answer = useMutation({
    mutationFn: async ({ seatId, ok }: { seatId: string; ok: boolean }) => {
      const seat = await api.get<Seat>(`/seats/${seatId}`);
      return ok
        ? api.post(`/seats/${seatId}/confirm`, { base_version_no: seat.version.version_no })
        : api.post(`/seats/${seatId}/decline`, { base_version_no: seat.version.version_no, reason_code: "other" });
    },
    onSuccess: (_, vars) => { toast(vars.ok ? "ok" : "info", vars.ok ? "Смена подтверждена" : "Отказ записан, ищем замену"); refresh(); },
    onError: (e: ApiError) => { toast("bad", e.message); refresh(); },
  });
  const unread = (feed.data ?? []).filter((n) => !n.read_at);
  const groups = useMemo(() => groupRepeats(feed.data ?? []), [feed.data]);
  return (
    <>
      <div className="between">
        <h1 style={{ marginBottom: 8 }}>События</h1>
        {unread.length > 0 && (
          <button className="ghost" onClick={() => unread.forEach((n) => read.mutate(n.notification_id))}>Прочитать все</button>
        )}
      </div>
      {feed.isLoading && <Skeleton />}
      {feed.data && feed.data.length === 0 && <EmptyState icon="bell" title="Пока тихо" text="Здесь появятся подтверждения смен, открытые места и важные события." />}
      {groups.map(({ head: n, ids, unread: fresh }) => {
        const p = n.template_params as Record<string, string>;
        const icon = ICON[n.kind] ?? ICON.digest;
        const seatId = p.seat_id;
        const markRead = () => ids.forEach((id) => read.mutate(id));
        return (
          <div className={`card notice fade-in${fresh === 0 ? " read" : ""}`} key={n.notification_id}>
            <div className={`ico ${icon.tone}`}>{icon.el}</div>
            <div>
              <div className="t">{fresh > 0 && <span className="unread" />}{n.kind === "escalation" && p.search_active === "yes" ? "Срочная замена: поиск идёт, следите" : KIND_TEXT[n.kind] ?? n.kind}{ids.length > 1 && <span className="pill">×{ids.length}</span>}</div>
              <div className="meta">{[p.duty_date_local, p.starts_local, p.site_name, p.resource_name].filter(Boolean).join(" · ")}</div>
              <div className="meta">{relative(n.created_at, tz)}</div>
            </div>
            <div className="actions">
              {n.kind === "confirmation" && seatId && fresh > 0 && (
                <>
                  <button onClick={() => { answer.mutate({ seatId, ok: true }); markRead(); }} disabled={answer.isPending}>Выйду</button>
                  <button className="danger" onClick={() => { answer.mutate({ seatId, ok: false }); markRead(); }} disabled={answer.isPending}>Не смогу</button>
                </>
              )}
              {seatId && <button className="ghost" onClick={() => navigate(seatLink(seatId))}>К месту</button>}
              {fresh > 0 && n.kind !== "confirmation" && <button className="ghost" onClick={markRead}>Прочитано</button>}
            </div>
          </div>
        );
      })}
    </>
  );
}
