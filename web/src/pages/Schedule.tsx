import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type ApiError, type Employee } from "../lib/api";
import { useOrgTz } from "../lib/cabinet";
import { addDaysKey, compareKeys, keyParts, keyWeekday, monthKey, todayKey, type DayKey } from "../lib/tz";
import { MONTHS_SHORT, WEEKDAYS, hoursLabel, plural } from "../lib/format";
import { useToast } from "../lib/toast";
import { ErrorText, useForm } from "../lib/ui";
import { BottomSheet } from "../lib/sheet";
import { ArrowLeft, Calendar, Check, Sparkles } from "../lib/icons";
import { DatePicker, dateText } from "../components/DatePicker";
import { MonthCalendar, monthGrid, type Cell } from "../components/MonthCalendar";
import { EmptyState, Skeleton } from "../components/EmptyState";
import { STATUS_TEXT, label } from "../components/labels";

// График собирается конструктором, а не строкой «D,D,-,-» (ADR 0024): цикл из окон каталога, предпросмотр по датам,
// календарь назначения с правкой конкретного дня. Контракт шаблона прежний — цикл токенов.
interface Template { template_id: string; name: string; cycle: string[]; is_active: boolean }
interface Assignment { assignment_id: string; employee_id: string; template_id: string; resource_id: string; anchor_date: string; valid_from: string; valid_to: string | null }
interface Resource { resource_id: string; name: string }
interface CatalogWindow { window_id: string; resource_id: string; resource_name: string; site_name: string; code: string; starts_local: string; duration_minutes: number; paid_minutes: number }
interface PlanDay { day: string; window_code: string | null; source: "cycle" | "exception"; starts_at: string | null; ends_at: string | null; duty_id: string | null; seat_id: string | null; seat_status: string | null; comment: string | null }
interface Applied { day: string; window_code: string | null; duties_created: number; seats_created: number; released_seats: number }

const OFF = "-";
const MIN_CYCLE = 2;
const MAX_CYCLE = 31;
const PREVIEW_DAYS = 21;
const PRESETS: { name: string; pattern: boolean[]; note?: string }[] = [
  { name: "Два через два", pattern: [true, true, false, false] },
  { name: "Три через три", pattern: [true, true, true, false, false, false] },
  { name: "Сутки через трое", pattern: [true, false, false, false] },
  { name: "Пятидневка", pattern: [true, true, true, true, true, false, false], note: "поставьте якорь на понедельник" },
];

const hm = (local: string) => local.slice(0, 5);
/** Окна с одинаковым кодом на разных постах — одна кнопка: код общий, время показываем первое. */
function byCode(windows: CatalogWindow[]): CatalogWindow[] {
  const seen = new Map<string, CatalogWindow>();
  for (const w of windows) if (!seen.has(w.code)) seen.set(w.code, w);
  return [...seen.values()];
}
const windowText = (w: CatalogWindow) => `${hm(w.starts_local)}, ${hoursLabel(w.duration_minutes)}`;

export default function Schedule() {
  const tz = useOrgTz();
  const today = todayKey(tz);
  const [opened, setOpened] = useState<Assignment | null>(null);
  const templates = useQuery({ queryKey: ["templates"], queryFn: () => api.get<Template[]>("/schedule-templates") });
  const assignments = useQuery({ queryKey: ["assignments"], queryFn: () => api.get<Assignment[]>("/schedule-assignments") });
  const staff = useQuery({ queryKey: ["employees-all"], queryFn: () => api.get<{ items: Employee[] }>("/employees?limit=200") });
  const resources = useQuery({ queryKey: ["resources"], queryFn: () => api.get<Resource[]>("/resources") });
  const windows = useQuery({ queryKey: ["shift-windows"], queryFn: () => api.get<CatalogWindow[]>("/shift-windows") });
  const nameOf = (id: string) => staff.data?.items.find((s) => s.employee_id === id)?.full_name ?? "сотрудник";
  const resourceOf = (id: string) => resources.data?.find((r) => r.resource_id === id)?.name ?? "пост";
  const templateOf = (id: string) => templates.data?.find((t) => t.template_id === id);

  if (opened) {
    return (
      <PlanEditor
        assignment={opened}
        employeeName={nameOf(opened.employee_id)}
        resourceName={resourceOf(opened.resource_id)}
        template={templateOf(opened.template_id)}
        windows={(windows.data ?? []).filter((w) => w.resource_id === opened.resource_id)}
        today={today}
        onBack={() => setOpened(null)}
      />
    );
  }
  return (
    <>
      <h1>График</h1>
      <TemplateBuilder windows={windows.data ?? []} today={today} />
      <AssignmentForm templates={templates.data ?? []} staff={staff.data?.items ?? []} resources={resources.data ?? []} today={today} />
      <h2>Назначения</h2>
      <ErrorText error={templates.error ?? assignments.error ?? windows.error} />
      {assignments.isLoading && <Skeleton count={2} />}
      {assignments.data?.length === 0 && (
        <EmptyState icon="calendar" title="Назначений нет" text="Создайте шаблон цикла и поставьте на него сотрудника — наряды появятся сами." />
      )}
      {assignments.data?.map((a) => {
        const template = templateOf(a.template_id);
        return (
          <div key={a.assignment_id} className="card assignment">
            <div>
              <strong>{nameOf(a.employee_id)}</strong>
              <div className="meta">{resourceOf(a.resource_id)} · {template?.name ?? "шаблон"}</div>
              <div className="meta">с {dateText(a.valid_from)}{a.valid_to ? ` по ${dateText(a.valid_to)}` : ""} · якорь {dateText(a.anchor_date)}</div>
            </div>
            <div className="row">
              {template && <CycleChips cycle={template.cycle} />}
              <button className="secondary" onClick={() => setOpened(a)}><Calendar /> Открыть график</button>
            </div>
          </div>
        );
      })}
    </>
  );
}

/** Цикл как ряд плашек: рабочий день — код окна, выходной — точка. */
function CycleChips({ cycle, onPick, active }: { cycle: string[]; onPick?: (index: number) => void; active?: number | null }) {
  return (
    <span className="cycle">
      {cycle.map((token, i) => {
        const off = token === OFF;
        const className = `slot${off ? " off" : ""}${active === i ? " active" : ""}`;
        const text = off ? "—" : token;
        return onPick ? (
          <button key={i} type="button" className={className} onClick={() => onPick(i)} aria-label={`День ${i + 1}: ${off ? "выходной" : token}`}>
            <span className="n">{i + 1}</span>
            <span className="v">{text}</span>
          </button>
        ) : (
          <span key={i} className={className}><span className="v">{text}</span></span>
        );
      })}
    </span>
  );
}

function TemplateBuilder({ windows, today }: { windows: CatalogWindow[]; today: DayKey }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const codes = useMemo(() => byCode(windows), [windows]);
  const main = codes[0]?.code ?? "D";
  const [draft, setDraft] = useState<string[] | null>(null);
  const [name, setName] = useState(PRESETS[0].name);
  const [editing, setEditing] = useState<number | null>(null);
  const cycle = draft ?? PRESETS[0].pattern.map((work) => (work ? main : OFF));
  const work = cycle.filter((t) => t !== OFF).length;
  const create = useMutation({
    mutationFn: () => api.post<Template>("/schedule-templates", { name: name.trim(), cycle }),
    onSuccess: () => {
      toast("ok", "Шаблон создан");
      queryClient.invalidateQueries({ queryKey: ["templates"] });
    },
    onError: (e: ApiError) => toast("bad", e.message),
  });
  const apply = (preset: (typeof PRESETS)[number]) => {
    setDraft(preset.pattern.map((w) => (w ? main : OFF)));
    setName(preset.name);
  };
  const resize = (delta: number) => {
    const next = [...cycle];
    if (delta > 0 && next.length < MAX_CYCLE) next.push(OFF);
    if (delta < 0 && next.length > MIN_CYCLE) next.pop();
    setDraft(next);
  };
  const pick = (code: string) => {
    if (editing === null) return;
    const next = [...cycle];
    next[editing] = code;
    setDraft(next);
    setEditing(null);
  };
  return (
    <section className="card builder">
      <strong>Шаблон цикла</strong>
      <p className="meta">Выберите готовый ритм или соберите свой: нажмите день, чтобы поставить смену или выходной.</p>
      <div className="row wrap">
        {PRESETS.map((p) => {
          const active = cycle.length === p.pattern.length && cycle.every((t, i) => (t !== OFF) === p.pattern[i]);
          return (
            <button key={p.name} type="button" className={`chip${active ? " active" : ""}`} onClick={() => apply(p)}>{p.name}</button>
          );
        })}
      </div>
      <CycleChips cycle={cycle} onPick={setEditing} active={editing} />
      <div className="row">
        <button type="button" className="secondary" onClick={() => resize(-1)} disabled={cycle.length <= MIN_CYCLE} aria-label="Убрать день">−</button>
        <span className="meta">{cycle.length} {plural(cycle.length, ["день", "дня", "дней"])} в цикле, {work} {plural(work, ["рабочий", "рабочих", "рабочих"])}</span>
        <button type="button" className="secondary" onClick={() => resize(1)} disabled={cycle.length >= MAX_CYCLE} aria-label="Добавить день">+</button>
      </div>
      <Preview cycle={cycle} today={today} />
      <label>Название<input required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} /></label>
      {codes.length === 0 && <p className="meta">У постов ещё нет окон смен — задайте их в разделе «Объекты», тогда цикл будет из реальных смен.</p>}
      <button type="button" disabled={!name.trim() || work === 0 || create.isPending} onClick={() => create.mutate()}>Создать шаблон</button>
      <ErrorText error={create.error} />
      <BottomSheet open={editing !== null} title={`День ${(editing ?? 0) + 1} цикла`} onClose={() => setEditing(null)}>
        <div className="grid">
          {codes.map((w) => (
            <button key={w.code} type="button" className="person-row" onClick={() => pick(w.code)}>
              <span className="name">{w.code} · {windowText(w)}</span>
              <span className="meta">{w.resource_name}, {w.site_name}</span>
            </button>
          ))}
          <button type="button" className="person-row" onClick={() => pick(OFF)}><span className="name">Выходной</span></button>
        </div>
      </BottomSheet>
    </section>
  );
}

/** Предпросмотр: как цикл ляжет на ближайшие дни, если поставить якорь на сегодня. */
function Preview({ cycle, today }: { cycle: string[]; today: DayKey }) {
  const days = Array.from({ length: PREVIEW_DAYS }, (_, i) => addDaysKey(today, i));
  return (
    <div className="preview">
      <span className="meta">Если начать сегодня:</span>
      <div className="strip">
        {days.map((key, i) => {
          const token = cycle[i % cycle.length];
          const { d, m } = keyParts(key);
          return (
            <span key={key} className={`cell${token === OFF ? " off" : ""}`} title={`${d} ${MONTHS_SHORT[m - 1]}`}>
              <span className="wd">{WEEKDAYS[keyWeekday(key)]}</span>
              <span className="dd">{d}</span>
              <span className="v">{token === OFF ? "—" : token}</span>
            </span>
          );
        })}
      </div>
    </div>
  );
}

function AssignmentForm({ templates, staff, resources, today }: { templates: Template[]; staff: Employee[]; resources: Resource[]; today: DayKey }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const form = useForm({ employee_id: "", template_id: "", resource_id: "", anchor_date: today, valid_from: today });
  const create = useMutation({
    mutationFn: () => api.post("/schedule-assignments", form.values),
    onSuccess: () => {
      toast("ok", "Сотрудник поставлен в график");
      form.reset();
      queryClient.invalidateQueries({ queryKey: ["assignments"] });
    },
    onError: (e: ApiError) => toast("bad", e.message),
  });
  const ready = form.values.employee_id && form.values.template_id && form.values.resource_id;
  return (
    <form className="card grid" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
      <strong>Поставить сотрудника в график</strong>
      <label>Сотрудник
        <select required {...form.bind("employee_id")}>
          <option value="">—</option>
          {staff.filter((s) => s.is_schedulable && s.status === "active").map((s) => <option key={s.employee_id} value={s.employee_id}>{s.full_name}</option>)}
        </select>
      </label>
      <label>Шаблон
        <select required {...form.bind("template_id")}>
          <option value="">—</option>
          {templates.map((t) => <option key={t.template_id} value={t.template_id}>{t.name} ({t.cycle.join(" ")})</option>)}
        </select>
      </label>
      <label>Пост
        <select required {...form.bind("resource_id")}>
          <option value="">—</option>
          {resources.map((r) => <option key={r.resource_id} value={r.resource_id}>{r.name}</option>)}
        </select>
      </label>
      <DatePicker label="Первый день цикла" value={form.values.anchor_date} onChange={(day) => form.set("anchor_date", day)} />
      <DatePicker label="Действует с" value={form.values.valid_from} onChange={(day) => form.set("valid_from", day)} />
      <button type="submit" disabled={!ready || create.isPending}>Назначить</button>
      <ErrorText error={create.error} />
    </form>
  );
}

/** Календарь назначения: цикл, правки дней и уже созданные смены; день правится нажатием. */
function PlanEditor({ assignment, employeeName, resourceName, template, windows, today, onBack }: {
  assignment: Assignment;
  employeeName: string;
  resourceName: string;
  template?: Template;
  windows: CatalogWindow[];
  today: DayKey;
  onBack: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [month, setMonth] = useState<DayKey>(monthKey(today));
  const [selected, setSelected] = useState<DayKey | null>(null);
  const grid = useMemo(() => monthGrid(month), [month]);
  const plan = useQuery({
    queryKey: ["plan", assignment.assignment_id, grid.start, grid.end],
    queryFn: () => api.get<PlanDay[]>(`/schedule-assignments/${assignment.assignment_id}/plan?from=${grid.start}&to=${grid.end}`),
  });
  const byDay = useMemo(() => new Map((plan.data ?? []).map((d) => [d.day, d])), [plan.data]);
  const refresh = (applied: Applied) => {
    const text = applied.released_seats > 0
      ? `День снят: ${applied.released_seats} ${plural(applied.released_seats, ["смена освободилась", "смены освободились", "смен освободилось"])} и ушла в замены`
      : applied.duties_created > 0 || applied.seats_created > 0
        ? "Смена поставлена в график"
        : "График обновлён";
    toast("ok", text);
    setSelected(null);
    queryClient.invalidateQueries({ queryKey: ["plan", assignment.assignment_id] });
    queryClient.invalidateQueries({ queryKey: ["duties"] });
  };
  const fail = (e: ApiError) => toast("bad", e.message);
  const save = useMutation({
    mutationFn: ({ day, code, comment }: { day: DayKey; code: string | null; comment: string }) =>
      api.put<Applied>(`/schedule-assignments/${assignment.assignment_id}/exceptions/${day}`, { window_code: code, comment: comment.trim() || null }),
    onSuccess: refresh,
    onError: fail,
  });
  const reset = useMutation({
    mutationFn: (day: DayKey) => api.del<Applied>(`/schedule-assignments/${assignment.assignment_id}/exceptions/${day}`),
    onSuccess: refresh,
    onError: fail,
  });
  const paint = (key: DayKey): Cell => {
    const day = byDay.get(key);
    if (!day) return { tone: "none", text: "вне графика", facts: null };
    const edited = day.source === "exception";
    if (!day.window_code) {
      return {
        tone: "none",
        text: edited ? "выходной по правке" : "выходной",
        facts: edited ? <span className="facts"><span className="mark warn"><Sparkles /></span></span> : null,
      };
    }
    return {
      tone: day.seat_id ? "ok" : "warn",
      text: `${day.window_code}${edited ? ", правка" : " по циклу"}${day.seat_id ? ", смена создана" : ""}`,
      facts: (
        <span className="facts">
          <span className="code">{day.window_code}</span>
          {day.seat_id && <span className="mark ok"><Check /></span>}
          {edited && <span className="mark warn"><Sparkles /></span>}
        </span>
      ),
    };
  };
  const chosen = selected ? byDay.get(selected) ?? null : null;
  return (
    <>
      <div className="row">
        <button className="ghost icon" onClick={onBack} aria-label="Назад к назначениям"><ArrowLeft /></button>
        <h1 style={{ margin: 0 }}>{employeeName}</h1>
      </div>
      <p className="meta">{resourceName} · {template?.name ?? "шаблон"} · цикл {template?.cycle.join(" ") ?? ""}</p>
      <ErrorText error={plan.error} />
      <MonthCalendar
        month={month}
        today={today}
        onMonthChange={setMonth}
        selected={selected}
        onSelect={setSelected}
        paint={paint}
        loading={plan.isLoading}
        title={`${employeeName}, ${resourceName}`}
        legend={<><span><i className="ok" /> смена создана</span><span><i className="warn" /> смена по графику</span><span>пусто — выходной</span><span>звёздочка — правка дня</span></>}
      />
      <DaySheet
        day={selected}
        plan={chosen}
        windows={windows}
        editable={selected !== null && compareKeys(selected, today) >= 0}
        busy={save.isPending || reset.isPending}
        onClose={() => setSelected(null)}
        onSave={(code, comment) => selected && save.mutate({ day: selected, code, comment })}
        onReset={() => selected && reset.mutate(selected)}
      />
    </>
  );
}

function DaySheet({ day, plan, windows, editable, busy, onClose, onSave, onReset }: {
  day: DayKey | null;
  plan: PlanDay | null;
  windows: CatalogWindow[];
  editable: boolean;
  busy: boolean;
  onClose: () => void;
  onSave: (code: string | null, comment: string) => void;
  onReset: () => void;
}) {
  const [comment, setComment] = useState("");
  const [shown, setShown] = useState<DayKey | null>(null);
  if (day !== shown) { // открыли другой день — показываем его комментарий, а не прошлый
    setShown(day);
    setComment(plan?.comment ?? "");
  }
  const current = plan?.window_code ?? null;
  return (
    <BottomSheet open={day !== null} title={day ? dateText(day) : ""} onClose={onClose}>
      {plan === null && <p className="meta">Этот день вне периода назначения.</p>}
      {plan && (
        <>
          <p className="meta">
            {plan.window_code ? `Смена ${plan.window_code}` : "Выходной"}
            {plan.source === "exception" ? " · правка дня" : " · по циклу"}
            {plan.seat_status ? ` · ${label(STATUS_TEXT, plan.seat_status)}` : ""}
            {plan.comment ? ` · ${plan.comment}` : ""}
          </p>
          {!editable && <p className="meta">Прошедший день правится через наряд, а не через график.</p>}
          {editable && (
            <>
              <div className="grid">
                {windows.map((w) => (
                  <button key={w.window_id} type="button" className={`person-row${current === w.code ? " active" : ""}`} disabled={busy} onClick={() => onSave(w.code, comment)}>
                    <span className="name">{w.code} · {windowText(w)}</span>
                    {current === w.code && <Check />}
                  </button>
                ))}
                <button type="button" className={`person-row${current === null ? " active" : ""}`} disabled={busy} onClick={() => onSave(null, comment)}>
                  <span className="name">Выходной</span>
                  {current === null && <Check />}
                </button>
              </div>
              <label style={{ marginTop: 8 }}>Комментарий, если нужно<input value={comment} maxLength={200} onChange={(e) => setComment(e.target.value)} /></label>
              {plan.source === "exception" && (
                <button type="button" className="secondary block" style={{ marginTop: 8 }} disabled={busy} onClick={onReset}>Вернуть по циклу</button>
              )}
            </>
          )}
        </>
      )}
    </BottomSheet>
  );
}
