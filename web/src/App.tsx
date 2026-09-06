import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError, type Me, type Notification } from "./lib/api";
import { currentUser, login, logout, userManager } from "./lib/auth";
import { CABINETS, CabinetProvider, TzProvider, type Cabinet, type CabinetKey } from "./lib/cabinet";
import { Bell, Calendar, Chart, Grid, Home, Pin, Search, Settings as SettingsIcon, Shield, Sparkles, User, Users } from "./lib/icons";
import { TabBar, type TabItem } from "./components/TabBar";
import GuardHome from "./pages/GuardHome";
import Board from "./pages/Board";
import Feed from "./pages/Feed";
import Profile from "./pages/Profile";
import Replacements from "./pages/Replacements";
import Subordinates, { SubordinateSchedule } from "./pages/Subordinates";
import TeamSchedule from "./pages/TeamSchedule";
import Searches from "./pages/Searches";
import Employees from "./pages/Employees";
import Teams from "./pages/Teams";
import Sites from "./pages/Sites";
import Schedule from "./pages/Schedule";
import Settings from "./pages/Settings";
import Reports from "./pages/Reports";
import SeatPage from "./pages/SeatPage";
import OwnerDashboard from "./pages/OwnerDashboard";

const Preview = import.meta.env.DEV ? lazy(() => import("./dev/Preview")) : null;

function Callback() {
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false); // StrictMode и повторный рендер не должны обрабатывать один code дважды
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    userManager
      .signinRedirectCallback()
      .then((user) => {
        const target = typeof user.state === "string" && user.state.startsWith("/") ? user.state : "/";
        navigate(target === "/callback" ? "/" : target, { replace: true });
      })
      .catch(async (exc: unknown) => {
        const existing = await currentUser();
        if (existing) {
          navigate("/", { replace: true }); // вход уже завершён (например, страница перезагружена на /callback)
          return;
        }
        setError(String(exc));
      });
  }, [navigate]);
  if (error) {
    return (
      <main className="center">
        <p className="error">Вход не завершён: {error}</p>
        <button onClick={() => { void userManager.clearStaleState().then(() => login("/")); }}>Повторить вход</button>
      </main>
    );
  }
  return <main className="center">Входим…</main>;
}

export default function App() {
  const location = useLocation();
  const isCallback = location.pathname === "/callback";
  const isPreview = Preview !== null && location.pathname.startsWith("/__preview");
  const [authed, setAuthed] = useState(false);
  useEffect(() => {
    if (isCallback || isPreview) return;
    currentUser().then((user) => {
      if (user) {
        setAuthed(true);
      } else {
        void login(location.pathname + location.search); // без промежуточного экрана: сразу форма Keycloak
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isCallback, isPreview]);
  if (isPreview && Preview) {
    return (
      <Suspense fallback={<main className="center">Превью…</main>}>
        <Preview />
      </Suspense>
    );
  }
  if (isCallback) return <Callback />;
  if (!authed) return <main className="center">Переходим ко входу…</main>;
  return <Shell />;
}

function navFor(me: Me, cabinet: Cabinet, unread: number): TabItem[] {
  const b = cabinet.base;
  const feed: TabItem = { to: `${b}/feed`, label: "События", icon: Bell, badge: unread }; // короче «Уведомлений»: влезает в бар на 320 px
  const profile: TabItem = { to: `${b}/profile`, label: "Профиль", icon: User };
  const my: TabItem[] = me.is_schedulable
    ? [
        { to: `${b}/my`, label: "Мои смены", icon: Shield },
        { to: `${b}/replacements`, label: "Замены", icon: Sparkles },
        { to: `${b}/board`, label: "Доска", icon: Grid },
      ]
    : [];
  switch (cabinet.key) {
    case "guard":
      return [
        { to: b, label: "Смены", icon: Calendar, end: true },
        { to: `${b}/replacements`, label: "Замены", icon: Sparkles },
        { to: `${b}/board`, label: "Доска", icon: Grid },
        feed,
        profile,
      ];
    case "commander":
      return [
        { to: b, label: "Наряды", icon: Calendar, end: true },
        { to: `${b}/searches`, label: "Поиски", icon: Search },
        { to: `${b}/subordinates`, label: "Подчинённые", icon: Users },
        feed,
        { to: `${b}/reports`, label: "Сводки", icon: Chart },
        ...my,
        profile,
      ];
    case "admin":
      return [
        { to: b, label: "Сотрудники", icon: Users, end: true },
        { to: `${b}/duties`, label: "Наряды", icon: Calendar },
        feed,
        { to: `${b}/searches`, label: "Поиски", icon: Search },
        { to: `${b}/reports`, label: "Сводки", icon: Chart },
        { to: `${b}/teams`, label: "Команды", icon: Users },
        { to: `${b}/sites`, label: "Объекты", icon: Pin },
        { to: `${b}/schedule`, label: "График", icon: Calendar },
        { to: `${b}/settings`, label: "Настройки", icon: SettingsIcon },
        profile,
      ];
    case "owner":
      return [
        { to: b, label: "Обзор", icon: Home, end: true },
        { to: `${b}/reports`, label: "Сводки", icon: Chart },
        { to: `${b}/duties`, label: "Наряды", icon: Calendar },
        feed,
        { to: `${b}/searches`, label: "Поиски", icon: Search },
        { to: `${b}/employees`, label: "Сотрудники", icon: Users },
        { to: `${b}/settings`, label: "Настройки", icon: SettingsIcon },
        profile,
      ];
  }
}

function CabinetRoutes({ me, cabinet }: { me: Me; cabinet: Cabinet }) {
  const shared = [
    <Route key="feed" path="feed" element={<Feed />} />,
    <Route key="profile" path="profile" element={<Profile me={me} />} />,
    <Route key="seat" path="seats/:seatId" element={<SeatPage me={me} />} />,
    <Route key="rest" path="*" element={<Navigate to={cabinet.base} replace />} />,
  ];
  switch (cabinet.key) {
    case "guard":
      return (
        <Routes>
          <Route index element={<GuardHome me={me} />} />
          <Route path="replacements" element={<Replacements />} />
          <Route path="board" element={<Board />} />
          {shared}
        </Routes>
      );
    case "commander":
      return (
        <Routes>
          <Route index element={<TeamSchedule me={me} />} />
          <Route path="searches" element={<Searches />} />
          <Route path="subordinates" element={<Subordinates />} />
          <Route path="subordinates/:employeeId" element={<SubordinateSchedule />} />
          {me.is_schedulable && <Route path="my" element={<GuardHome me={me} />} />}
          {me.is_schedulable && <Route path="replacements" element={<Replacements />} />}
          {me.is_schedulable && <Route path="board" element={<Board />} />}
          <Route path="reports" element={<Reports />} />
          {shared}
        </Routes>
      );
    case "admin":
      return (
        <Routes>
          <Route index element={<Employees />} />
          <Route path="duties" element={<TeamSchedule me={me} />} />
          <Route path="searches" element={<Searches />} />
          <Route path="teams" element={<Teams me={me} />} />
          <Route path="sites" element={<Sites />} />
          <Route path="schedule" element={<Schedule />} />
          <Route path="settings" element={<Settings />} />
          <Route path="reports" element={<Reports />} />
          {shared}
        </Routes>
      );
    case "owner":
      return (
        <Routes>
          <Route index element={<OwnerDashboard />} />
          <Route path="reports" element={<Reports />} />
          <Route path="duties" element={<TeamSchedule me={me} />} />
          <Route path="searches" element={<Searches />} />
          <Route path="employees" element={<Employees />} />
          <Route path="settings" element={<Settings />} />
          {shared}
        </Routes>
      );
  }
}

/** Одна оболочка на все кабинеты: без верхней шапки, всё управление — нижняя панель разделов. */
export function CabinetApp({ me, cabinet }: { me: Me; cabinet: Cabinet }) {
  const mobile = cabinet.key === "guard";
  const feed = useQuery({ queryKey: ["feed"], queryFn: () => api.get<Notification[]>("/me/notifications?limit=100"), refetchInterval: 60000 });
  const unread = (feed.data ?? []).filter((n) => !n.read_at).length;
  return (
    <CabinetProvider value={cabinet}>
      <TzProvider value={me.organization_timezone}>
      <div className={`shell ${mobile ? "mobile" : "desktop"}`}>
        <main>
          <Routes>
            <Route path="/" element={<Navigate to={cabinet.base} replace />} />
            <Route path={`${cabinet.base}/*`} element={<CabinetRoutes me={me} cabinet={cabinet} />} />
            <Route path="*" element={<Navigate to={cabinet.base} replace />} />
          </Routes>
        </main>
        <TabBar items={navFor(me, cabinet, unread)} context={`${me.full_name} · ${me.organization_name}`} />
      </div>
      </TzProvider>
    </CabinetProvider>
  );
}

function Shell() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => api.get<Me>("/me"), retry: false });
  if (me.isLoading) return <main className="center">Загрузка профиля…</main>;
  if (me.isError || !me.data) {
    const failure = me.error as ApiError | undefined;
    const text =
      failure?.status === 401
        ? `Сервер не принял токен входа (${failure.code}: ${failure.message}). Выйдите и войдите заново.`
        : "Учётная запись не привязана к сотруднику или доступ приостановлен.";
    return (
      <main className="center">
        <p className="error">{text}</p>
        <button onClick={() => void logout()}>Выйти</button>
      </main>
    );
  }
  const cabinet = CABINETS[me.data.role as CabinetKey] ?? CABINETS.guard;
  return <CabinetApp me={me.data} cabinet={cabinet} />;
}
