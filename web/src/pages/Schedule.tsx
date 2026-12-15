import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Employee } from "../lib/api";
import { useOrgTz } from "../lib/cabinet";
import { todayKey } from "../lib/tz";
import { ErrorText, useForm } from "../lib/ui";

interface Template { template_id: string; name: string; cycle: string[]; is_active: boolean }
interface Assignment { assignment_id: string; employee_id: string; template_id: string; resource_id: string; anchor_date: string; valid_from: string; valid_to: string | null }
interface Resource { resource_id: string; name: string }

export default function Schedule() {
  const queryClient = useQueryClient();
  const today = todayKey(useOrgTz());
  const templates = useQuery({ queryKey: ["templates"], queryFn: () => api.get<Template[]>("/schedule-templates") });
  const assignments = useQuery({ queryKey: ["assignments"], queryFn: () => api.get<Assignment[]>("/schedule-assignments") });
  const staff = useQuery({ queryKey: ["employees-all"], queryFn: () => api.get<{ items: Employee[] }>("/employees?limit=200") });
  const resources = useQuery({ queryKey: ["resources"], queryFn: () => api.get<Resource[]>("/resources") });
  const template = useForm({ name: "", cycle: "D,D,-,-" });
  const assignment = useForm({ employee_id: "", template_id: "", resource_id: "", anchor_date: today, valid_from: today });
  const createTemplate = useMutation({
    mutationFn: () => api.post("/schedule-templates", { name: template.values.name, cycle: template.values.cycle.split(",").map((t) => t.trim()) }),
    onSuccess: () => { template.reset(); queryClient.invalidateQueries({ queryKey: ["templates"] }); },
  });
  const createAssignment = useMutation({
    mutationFn: () => api.post("/schedule-assignments", assignment.values),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["assignments"] }),
  });
  const end = useMutation({
    mutationFn: (id: string) => api.patch(`/schedule-assignments/${id}`, { valid_to: today }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["assignments"] }),
  });
  const name = (id: string) => staff.data?.items.find((s) => s.employee_id === id)?.full_name ?? id.slice(0, 8);
  const loadError = templates.error ?? assignments.error ?? staff.error ?? resources.error;
  if (loadError) return <><h1>График</h1><p>Не удалось загрузить график.</p><ErrorText error={loadError} /></>;
  if (!templates.data || !assignments.data || !resources.data || !staff.data) return <p>Загружаем график…</p>;
  return (
    <>
      <h1>График</h1>
      <div className="grid two">
        <form className="card grid" onSubmit={(e) => { e.preventDefault(); createTemplate.mutate(); }}>
          <strong>Шаблон цикла</strong>
          <label>Название<input required {...template.bind("name")} /></label>
          <label>Цикл (коды окон через запятую, «-» выходной)<input required {...template.bind("cycle")} /></label>
          <button type="submit">Создать</button>
        </form>
        <form className="card grid" onSubmit={(e) => { e.preventDefault(); createAssignment.mutate(); }}>
          <strong>Назначить сотрудника на ресурс</strong>
          <label>Сотрудник
            <select required {...assignment.bind("employee_id")}>
              <option value="">—</option>
              {staff.data?.items.filter((s) => s.is_schedulable).map((s) => <option key={s.employee_id} value={s.employee_id}>{s.full_name}</option>)}
            </select>
          </label>
          <label>Шаблон
            <select required {...assignment.bind("template_id")}>
              <option value="">—</option>
              {templates.data?.map((t) => <option key={t.template_id} value={t.template_id}>{t.name} ({t.cycle.join(" ")})</option>)}
            </select>
          </label>
          <label>Ресурс
            <select required {...assignment.bind("resource_id")}>
              <option value="">—</option>
              {resources.data?.map((r) => <option key={r.resource_id} value={r.resource_id}>{r.name}</option>)}
            </select>
          </label>
          <label>Якорь цикла<input type="date" required {...assignment.bind("anchor_date")} /></label>
          <label>Действует с<input type="date" required {...assignment.bind("valid_from")} /></label>
          <button type="submit">Назначить</button>
        </form>
      </div>
      <ErrorText error={createTemplate.error ?? createAssignment.error ?? end.error} />
      <h2>Назначения</h2>
      <div className="scroll">
        <table>
          <thead><tr><th>Сотрудник</th><th>Шаблон</th><th>Ресурс</th><th>Якорь</th><th>С</th><th>По</th><th></th></tr></thead>
          <tbody>
            {assignments.data?.map((a) => (
              <tr key={a.assignment_id}>
                <td>{name(a.employee_id)}</td>
                <td>{templates.data?.find((t) => t.template_id === a.template_id)?.name}</td>
                <td>{resources.data?.find((r) => r.resource_id === a.resource_id)?.name}</td>
                <td>{a.anchor_date}</td>
                <td>{a.valid_from}</td>
                <td>{a.valid_to ?? "—"}</td>
                <td>{!a.valid_to && <button className="danger" onClick={() => end.mutate(a.assignment_id)}>Завершить сегодня</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
