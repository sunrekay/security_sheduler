import { useState } from "react";
import { BottomSheet } from "../lib/sheet";
import { Calendar } from "../lib/icons";
import { useOrgTz } from "../lib/cabinet";
import { keyParts, monthKey, todayKey, type DayKey } from "../lib/tz";
import { MONTHS_SHORT } from "../lib/format";
import { MonthCalendar } from "./MonthCalendar";

/** «6 сен 2026» для кнопки выбора даты. */
export function dateText(key: string): string {
  const { y, m, d } = keyParts(key as DayKey);
  return `${d} ${MONTHS_SHORT[m - 1]} ${y}`;
}

/** Выбор даты по-русски: кнопка с датой и наш календарь месяца в шторке. Системный выбор даты идёт на языке устройства. */
export function DatePicker({ label, value, onChange }: { label: string; value: string; onChange: (day: string) => void }) {
  const today = todayKey(useOrgTz());
  const [open, setOpen] = useState(false);
  const [month, setMonth] = useState<DayKey>(monthKey((value || today) as DayKey));
  return (
    <>
      <label className="date-field">
        {label}
        <button type="button" className="secondary date-btn" aria-haspopup="dialog" onClick={() => { setMonth(monthKey((value || today) as DayKey)); setOpen(true); }}>
          <Calendar /> {value ? dateText(value) : "выбрать дату"}
        </button>
      </label>
      <BottomSheet open={open} title={label} onClose={() => setOpen(false)}>
        <MonthCalendar
          month={month}
          today={today}
          onMonthChange={setMonth}
          selected={(value || null) as DayKey | null}
          onSelect={(day) => { onChange(day); setOpen(false); }}
          compact
          legend={false}
        />
      </BottomSheet>
    </>
  );
}
