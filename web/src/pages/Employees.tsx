import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { EMPLOYEE_STATUS_TEXT } from "../components/labels";
import { api, ROLE_LABEL, type ApiError, type Employee } from "../lib/api";
import { useOrgTz } from "../lib/cabinet";
import { todayKey } from "../lib/tz";
import { useToast } from "../lib/toast";
import { plural } from "../lib/format";
import { Check } from "../lib/icons";
import { ConfirmSheet } from "../components/ConfirmSheet";
import { ErrorText, useForm } from "../lib/ui";

interface Clearance { clearance_id: string; site_id: string; granted_at: string; expires_at: string | null }
interface Site { site_id: string; name: string }

export default function Employees() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [dismissing, setDismissing] = useState<Employee | null>(null);
  const list = useQuery({ queryKey: ["employees"], queryFn: () => api.get<{ items: Employee[] }>("/employees?limit=200") });
  const sites = useQuery({ queryKey: ["sites"], queryFn: () => api.get<Site[]>("/sites") });
  const form = useForm({ full_name: "", role: "guard", phone: "" });
  const [issued, setIssued] = useState<{ username: string; password: string } | null>(null);
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["employees"] });
    queryClient.invalidateQueries({ queryKey: ["clearances"] }); // увольнение снимает допуски (ADR 0023)
  };
  const create = useMutation({
    mutationFn: () => api.post("/employees", { full_name: form.values.full_name, role: form.values.role, phone: form.values.phone || undefined }),
    onSuccess: () => { form.reset(); refresh(); },
  });
  const login = useMutation({
    mutationFn: ({ id, loginName, password }: { id: string; loginName: string; password: string }) =>
      api.post<{ username: string; password: string }>(`/employees/${id}/login`, { login: loginName, password: password || undefined }),
    onSuccess: (data) => { setIssued(data); refresh(); },
  });
  const reset = useMutation({
    mutationFn: ({ id, password }: { id: string; password: string }) =>
      api.post<{ password: string }>(`/employees/${id}/login/reset-password`, { password: password || undefined }),
    onSuccess: (data, vars) => setIssued({ username: list.data?.items.find((e) => e.employee_id === vars.id)?.login ?? "тот же", password: data.password }),
  });
  const status = useMutation({
    mutationFn: ({ id, value }: { id: string; value: string }) => api.patch(`/employees/${id}`, { status: value }),
    onSuccess: (_data, vars) => {
      setDismissing(null);
      if (vars.value === "dismissed") toast("ok", "Сотрудник уволен: допуски сняты, будущие смены освободились");
      refresh();
    },
    onError: (e: ApiError) => toast("bad", e.message),
  });
  const error = list.error ?? create.error ?? login.error ?? reset.error;  // ошибки статуса показываем всплывающим сообщением
  return (
    <>
      <h1>Сотрудники</h1>
      <form className="grid card" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
        <label>ФИО<input required maxLength={200} {...form.bind("full_name")} /></label>
        <label>Роль
          <select {...form.bind("role")}>
            {(["guard", "commander", "admin", "owner"] as const).map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
          </select>
        </label>
        <label>Телефон<input placeholder="+79001234567" pattern="^\+[1-9][0-9]{7,14}$" title="Телефон в международном формате: +79001234567" {...form.bind("phone")} /></label>
        <button type="submit" disabled={create.isPending}>Добавить</button>
      </form>
      {issued && (
        <div className="card">
          <strong>Выдайте сотруднику логин и пароль:</strong> {issued.username} / <code>{issued.password}</code>
          <button className="secondary" onClick={() => setIssued(null)}>Скрыть</button>
        </div>
      )}
      <ErrorText error={error} />
      <div className="scroll">
        <table>
          <thead><tr><th>ФИО</th><th>Роль</th><th>Статус</th><th>Телефон</th><th>Логин</th><th>Допуски</th><th></th></tr></thead>
          <tbody>
            {list.data?.items.map((emp) => (
              <tr key={emp.employee_id}>
                <td>{emp.full_name}</td>
                <td>{ROLE_LABEL[emp.role]}</td>
                <td>
                  <select value={emp.status} onChange={(e) => (e.target.value === "dismissed" ? setDismissing(emp) : status.mutate({ id: emp.employee_id, value: e.target.value }))}>
                    {["active", "on_leave", "suspended", "dismissed"].map((s) => <option key={s} value={s}>{EMPLOYEE_STATUS_TEXT[s]}</option>)}
                  </select>
                </td>
                <td>{emp.phone ?? "—"}</td>
                <td>
                  {emp.has_login ? emp.login : <LoginIssue onIssue={(name, password) => login.mutate({ id: emp.employee_id, loginName: name, password })} />}
                  {emp.has_login && <PasswordReset onReset={(password) => reset.mutate({ id: emp.employee_id, password })} />}
                </td>
                <td><Clearances employeeId={emp.employee_id} sites={sites.data ?? []} dismissed={emp.status === "dismissed"} /></td>
                <td className="meta">{emp.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ConfirmSheet
        open={dismissing !== null}
        title={`Уволить ${dismissing?.full_name ?? ""}?`}
        text="Допуски на объекты будут сняты, будущие смены освободятся и уйдут в замены. Принять сотрудника обратно можно, но допуски придётся выдать заново."
        confirmLabel="Уволить"
        danger
        busy={status.isPending}
        onClose={() => setDismissing(null)}
        onConfirm={() => dismissing && status.mutate({ id: dismissing.employee_id, value: "dismissed" })}
      />
    </>
  );
}

const PASSWORD_HINT = "8–64 символа, хотя бы одна цифра и одна строчная буква; пусто — сгенерировать";

function LoginIssue({ onIssue }: { onIssue: (login: string, password: string) => void }) {
  const [value, setValue] = useState("");
  const [password, setPassword] = useState("");
  return (
    <span className="row">
      <input placeholder="логин" pattern="^[a-z][a-z0-9_]{2,31}$" title="Логин: латинские строчные буквы, цифры и _, от 3 до 32 символов, первая — буква" value={value} onChange={(e) => setValue(e.target.value)} style={{ width: 110 }} />
      <input placeholder="пароль" title={PASSWORD_HINT} value={password} onChange={(e) => setPassword(e.target.value)} style={{ width: 130 }} />
      <button className="secondary" disabled={!value} onClick={() => { onIssue(value, password); setPassword(""); }}>выдать</button>
    </span>
  );
}

function PasswordReset({ onReset }: { onReset: (password: string) => void }) {
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  if (!open) {
    return <button className="secondary" onClick={() => setOpen(true)}>новый пароль</button>;
  }
  return (
    <span className="row">
      <input placeholder="новый пароль" title={PASSWORD_HINT} value={password} onChange={(e) => setPassword(e.target.value)} style={{ width: 130 }} />
      <button className="secondary" onClick={() => { onReset(password); setPassword(""); setOpen(false); }}>задать</button>
      <button className="secondary" onClick={() => setOpen(false)}>отмена</button>
    </span>
  );
}

function Clearances({ employeeId, sites, dismissed }: { employeeId: string; sites: Site[]; dismissed: boolean }) {
  // Допуск — переключатель: выдать одним касанием, отозвать после подтверждения (отзыв открывает будущие смены на объекте).
  const queryClient = useQueryClient();
  const toast = useToast();
  const today = todayKey(useOrgTz());
  const [revoking, setRevoking] = useState<Site | null>(null);
  const list = useQuery({ queryKey: ["clearances", employeeId], queryFn: () => api.get<Clearance[]>(`/employees/${employeeId}/clearances`) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["clearances", employeeId] });
  const fail = (e: ApiError) => { toast("bad", e.message); refresh(); };
  const grant = useMutation({
    mutationFn: (siteId: string) => api.post<{ restored_seats: number }>(`/employees/${employeeId}/clearances/${siteId}`, { granted_at: today }),
    onSuccess: (data) => { // ADR 0019: повторная выдача возвращает сотрудника на смены, открытые отзывом
      const n = data.restored_seats;
      toast("ok", n ? `Допуск выдан, сотрудник вернулся на ${n} ${plural(n, ["смену", "смены", "смен"])}` : "Допуск выдан");
      refresh();
    },
    onError: fail,
  });
  const revoke = useMutation({
    mutationFn: (siteId: string) => api.del(`/employees/${employeeId}/clearances/${siteId}`),
    onSuccess: () => { setRevoking(null); toast("ok", "Допуск отозван"); refresh(); },
    onError: fail,
  });
  const granted = new Set(list.data?.map((c) => c.site_id));
  const busy = grant.isPending || revoke.isPending || dismissed;  // уволенному допуск не выдаётся (ADR 0023)
  return (
    <>
      <span className="row">
        {sites.map((site) => {
          const has = granted.has(site.site_id);
          return (
            <button key={site.site_id} type="button" className={`clearance${has ? "" : " secondary"}`} aria-pressed={has} disabled={busy} title={has ? "Допуск есть, нажмите, чтобы отозвать" : "Допуска нет, нажмите, чтобы выдать"} onClick={() => (has ? setRevoking(site) : grant.mutate(site.site_id))}>
              {has && <Check />} {site.name}
            </button>
          );
        })}
        {sites.length === 0 && <span className="meta">объектов пока нет</span>}
        {dismissed && <span className="meta">уволен — допуски сняты</span>}
      </span>
      <ConfirmSheet
        open={revoking !== null}
        title={`Отозвать допуск на «${revoking?.name ?? ""}»?`}
        text="Сотрудник перестанет попадать в наряды этого объекта, а его будущие смены там откроются для замены."
        confirmLabel="Отозвать допуск"
        danger
        busy={revoke.isPending}
        onClose={() => setRevoking(null)}
        onConfirm={() => revoking && revoke.mutate(revoking.site_id)}
      />
    </>
  );
}
