import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Employee, type Me } from "../lib/api";
import { ErrorText } from "../lib/ui";

interface Team { team_id: string; name: string; commander_id: string; is_active: boolean }
interface Member { employee_id: string; joined_at: string }
interface Resource { resource_id: string; name: string; site_id: string; team_id: string | null; is_active: boolean }

export default function Teams({ me }: { me: Me }) {
  const isStaff = me.role === "admin" || me.role === "owner";
  const queryClient = useQueryClient();
  const teams = useQuery({ queryKey: ["teams"], queryFn: () => api.get<Team[]>("/teams") });
  const staff = useQuery({ queryKey: ["employees-all"], queryFn: () => api.get<{ items: Employee[] }>("/employees?limit=200"), enabled: isStaff });
  const resources = useQuery({ queryKey: ["resources"], queryFn: () => api.get<Resource[]>("/resources"), enabled: isStaff });
  const [name, setName] = useState("");
  const [commander, setCommander] = useState("");
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["teams"] });
  const create = useMutation({ mutationFn: () => api.post("/teams", { name, commander_id: commander }), onSuccess: () => { setName(""); refresh(); } });
  return (
    <>
      <h1>Команды</h1>
      {isStaff && (
        <form className="grid card" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
          <label>Название<input required value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label>Командир
            <select required value={commander} onChange={(e) => setCommander(e.target.value)}>
              <option value="">—</option>
              {staff.data?.items.filter((s) => s.role === "commander").map((s) => <option key={s.employee_id} value={s.employee_id}>{s.full_name}</option>)}
            </select>
          </label>
          <button type="submit">Создать</button>
        </form>
      )}
      <ErrorText error={teams.error ?? resources.error ?? staff.error ?? create.error} />
      {teams.data?.map((team) => (
        <TeamCard key={team.team_id} team={team} staff={staff.data?.items ?? []} resources={resources.isError ? [] : resources.data ?? []} isStaff={isStaff} />
      ))}
    </>
  );
}

function TeamCard({ team, staff, resources, isStaff }: { team: Team; staff: Employee[]; resources: Resource[]; isStaff: boolean }) {
  const queryClient = useQueryClient();
  const members = useQuery({ queryKey: ["team-members", team.team_id], queryFn: () => api.get<Member[]>(`/teams/${team.team_id}/members`) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["team-members", team.team_id] });
  const add = useMutation({ mutationFn: (employeeId: string) => api.post(`/teams/${team.team_id}/members/${employeeId}`), onSuccess: refresh });
  const remove = useMutation({ mutationFn: (employeeId: string) => api.del(`/teams/${team.team_id}/members/${employeeId}`), onSuccess: refresh });
  const assigned = resources.filter((r) => r.team_id === team.team_id).map((r) => r.resource_id);
  const [draft, setDraft] = useState<string[] | null>(null);
  const picked = draft ?? assigned;
  const changed = picked.length !== assigned.length || picked.some((id) => !assigned.includes(id));
  const setResources = useMutation({
    mutationFn: (ids: string[]) => api.put(`/teams/${team.team_id}/resources`, { resource_ids: ids }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["resources"] });
      setDraft(null);
    },
  });
  const saveResources = () => {
    if (!changed || setResources.isPending) return;
    if (!picked.length && !window.confirm(`Открепить все ресурсы от команды «${team.name}»?`)) return;
    setResources.mutate(picked);
  };
  const [candidate, setCandidate] = useState("");
  const memberIds = new Set(members.data?.map((m) => m.employee_id));
  return (
    <div className="card">
      <div className="row">
        <strong>{team.name}</strong>
        <span className="meta">командир: {staff.find((s) => s.employee_id === team.commander_id)?.full_name ?? team.commander_id.slice(0, 8)}</span>
      </div>
      <ErrorText error={members.error ?? add.error ?? remove.error ?? setResources.error} />
      <ul>
        {members.data?.map((m) => (
          <li key={m.employee_id} className="row">
            {staff.find((s) => s.employee_id === m.employee_id)?.full_name ?? m.employee_id.slice(0, 8)}
            <button className="secondary" onClick={() => remove.mutate(m.employee_id)}>убрать</button>
          </li>
        ))}
      </ul>
      {staff.length > 0 && (
        <div className="row">
          <select value={candidate} onChange={(e) => setCandidate(e.target.value)}>
            <option value="">— добавить сотрудника —</option>
            {staff.filter((s) => s.is_schedulable && !memberIds.has(s.employee_id)).map((s) => <option key={s.employee_id} value={s.employee_id}>{s.full_name}</option>)}
          </select>
          <button disabled={!candidate} onClick={() => { add.mutate(candidate); setCandidate(""); }}>Добавить</button>
        </div>
      )}
      {isStaff && resources.length > 0 && (
        <div className="row">
          <select multiple aria-label="Ресурсы команды" disabled={setResources.isPending} value={picked} onChange={(e) => setDraft([...e.target.selectedOptions].map((o) => o.value))}>
            {resources.map((r) => <option key={r.resource_id} value={r.resource_id}>{r.name}</option>)}
          </select>
          <button className="secondary" disabled={!changed || setResources.isPending} onClick={saveResources}>Закрепить ресурсы</button>
        </div>
      )}
    </div>
  );
}
