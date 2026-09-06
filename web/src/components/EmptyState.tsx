import type { ReactNode } from "react";
import { Bell, Calendar, Shield } from "../lib/icons";

/** Пустое состояние с подсказкой и, если есть куда, главным действием прямо здесь. */
export function EmptyState({ title, text, icon = "calendar", action }: { title: string; text?: string; icon?: "calendar" | "shield" | "bell"; action?: ReactNode }) {
  const Icon = icon === "shield" ? Shield : icon === "bell" ? Bell : Calendar;
  return (
    <div className="empty fade-in">
      <Icon strokeWidth={1.2} />
      <strong>{title}</strong>
      {text && <span>{text}</span>}
      {action && <div className="action">{action}</div>}
    </div>
  );
}

export function Skeleton({ count = 3 }: { count?: number }) {
  return (
    <>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="skeleton" />
      ))}
    </>
  );
}
