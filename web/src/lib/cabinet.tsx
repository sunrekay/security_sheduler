import { createContext, useContext } from "react";

export type CabinetKey = "owner" | "admin" | "commander" | "guard";

export interface Cabinet {
  key: CabinetKey;
  base: string;
  title: string;
}

// Кабинет определяется ролью из GET /me; адрес чужого кабинета ведёт в свой.
export const CABINETS: Record<CabinetKey, Cabinet> = {
  owner: { key: "owner", base: "/owner", title: "Кабинет руководителя" },
  admin: { key: "admin", base: "/admin", title: "Кабинет администратора" },
  commander: { key: "commander", base: "/commander", title: "Кабинет командира" },
  guard: { key: "guard", base: "/guard", title: "Кабинет охранника" },
};

const CabinetContext = createContext<Cabinet>(CABINETS.guard);
export const CabinetProvider = CabinetContext.Provider;

// Зона организации: границы дня, «сегодня» и календарь считаются в ней, а не в зоне браузера.
const TzContext = createContext<string>("Europe/Moscow");
export const TzProvider = TzContext.Provider;
export function useOrgTz(): string {
  return useContext(TzContext);
}

export function useCabinet() {
  const cabinet = useContext(CabinetContext);
  return { ...cabinet, seatLink: (seatId: string) => `${cabinet.base}/seats/${seatId}` };
}
