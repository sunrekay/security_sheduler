import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { ErrorText, useForm } from "../lib/ui";
import { TimezoneSelect, timezoneLabel } from "../components/TimezoneSelect";

interface Site { site_id: string; name: string; address: string | null; timezone: string; is_active: boolean }
interface Resource { resource_id: string; site_id: string; kind: string; name: string; headcount: number; is_active: boolean }
interface Window { window_id: string; code: string; starts_local: string; duration_minutes: number; paid_minutes: number }

export default function Sites() {
  const queryClient = useQueryClient();
  const sites = useQuery({ queryKey: ["sites"], queryFn: () => api.get<Site[]>("/sites") });
  const resources = useQuery({ queryKey: ["resources"], queryFn: () => api.get<Resource[]>("/resources") });
  const site = useForm({ name: "", address: "", timezone: "Europe/Moscow" });
  const resource = useForm({ site_id: "", kind: "post", name: "", headcount: "1" });
  const createSite = useMutation({
    mutationFn: () => api.post("/sites", { name: site.values.name, address: site.values.address || undefined, timezone: site.values.timezone }),
    onSuccess: () => { site.reset(); queryClient.invalidateQueries({ queryKey: ["sites"] }); },
  });
  const createResource = useMutation({
    mutationFn: () => api.post("/resources", { site_id: resource.values.site_id, kind: resource.values.kind, name: resource.values.name, headcount: Number(resource.values.headcount) }),
    onSuccess: () => { resource.reset(); queryClient.invalidateQueries({ queryKey: ["resources"] }); },
  });
  return (
    <>
      <h1>Объекты и ресурсы</h1>
      <div className="grid two">
        <form className="card grid" onSubmit={(e) => { e.preventDefault(); createSite.mutate(); }}>
          <strong>Новый объект</strong>
          <label>Название<input required {...site.bind("name")} /></label>
          <label>Адрес<input {...site.bind("address")} /></label>
          <label>Часовой пояс<TimezoneSelect required {...site.bind("timezone")} /></label>
          <button type="submit">Создать</button>
        </form>
        <form className="card grid" onSubmit={(e) => { e.preventDefault(); createResource.mutate(); }}>
          <strong>Новый ресурс</strong>
          <label>Объект
            <select required {...resource.bind("site_id")}>
              <option value="">—</option>
              {sites.data?.map((s) => <option key={s.site_id} value={s.site_id}>{s.name}</option>)}
            </select>
          </label>
          <label>Тип
            <select {...resource.bind("kind")}>
              <option value="post">пост</option>
              <option value="vehicle">экипаж</option>
            </select>
          </label>
          <label>Название<input required {...resource.bind("name")} /></label>
          <label>Мест на посту (1 или 2)<input type="number" min={1} max={2} {...resource.bind("headcount")} /></label>
          <button type="submit">Создать</button>
        </form>
      </div>
      <ErrorText error={sites.error ?? resources.error ?? createSite.error ?? createResource.error} />
      {sites.data?.map((s) => (
        <section key={s.site_id} className="card">
          <strong>{s.name}</strong> <span className="meta">{[s.address, timezoneLabel(s.timezone)].filter(Boolean).join(" · ")}</span>
          {resources.data?.filter((r) => r.site_id === s.site_id).map((r) => <ResourceRow key={r.resource_id} resource={r} />)}
        </section>
      ))}
    </>
  );
}

function ResourceRow({ resource }: { resource: Resource }) {
  const queryClient = useQueryClient();
  const windows = useQuery({ queryKey: ["windows", resource.resource_id], queryFn: () => api.get<Window[]>(`/resources/${resource.resource_id}/windows`) });
  const [draft, setDraft] = useState<Window[] | null>(null);
  const save = useMutation({
    mutationFn: (items: Window[]) => api.put(`/resources/${resource.resource_id}/windows`, { windows: items.map(({ code, starts_local, duration_minutes, paid_minutes }) => ({ code, starts_local, duration_minutes, paid_minutes })) }),
    onSuccess: () => { setDraft(null); queryClient.invalidateQueries({ queryKey: ["windows", resource.resource_id] }); },
  });
  const rows = draft ?? windows.data ?? [];
  const update = (i: number, patch: Partial<Window>) => setDraft(rows.map((w, idx) => (idx === i ? { ...w, ...patch } : w)));
  return (
    <div className="sub">
      <div className="row">
        <span>{resource.kind === "post" ? "Пост" : "Экипаж"} · {resource.name} · мест {resource.headcount}</span>
        <button className="secondary" onClick={() => setDraft([...rows, { window_id: "", code: "", starts_local: "08:00", duration_minutes: 720, paid_minutes: 660 }])}>+ окно</button>
        {draft && <button onClick={() => save.mutate(draft)}>Сохранить окна</button>}
      </div>
      <ErrorText error={windows.error ?? save.error} />
      <div className="scroll">
        <table>
          <thead><tr><th>Код</th><th>Начало</th><th>Длительность, мин</th><th>Оплачиваемых, мин</th><th></th></tr></thead>
          <tbody>
            {rows.map((w, i) => (
              <tr key={i}>
                <td><input value={w.code} maxLength={8} onChange={(e) => update(i, { code: e.target.value })} /></td>
                <td><input type="time" value={w.starts_local.slice(0, 5)} onChange={(e) => update(i, { starts_local: e.target.value })} /></td>
                <td><input type="number" min={60} max={1440} value={w.duration_minutes} onChange={(e) => update(i, { duration_minutes: Number(e.target.value) })} /></td>
                <td><input type="number" min={0} max={1440} value={w.paid_minutes} onChange={(e) => update(i, { paid_minutes: Number(e.target.value) })} /></td>
                <td><button className="danger" onClick={() => setDraft(rows.filter((_, idx) => idx !== i))}>×</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
