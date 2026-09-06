import { Bell, Calendar, Shield } from "../lib/icons";

export function EmptyState({ title, text, icon = "calendar" }: { title: string; text?: string; icon?: "calendar" | "shield" | "bell" }) {
  const Icon = icon === "shield" ? Shield : icon === "bell" ? Bell : Calendar;
  return (
    <div className="empty fade-in">
      <Icon strokeWidth={1.2} />
      <strong>{title}</strong>
      {text && <span>{text}</span>}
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
