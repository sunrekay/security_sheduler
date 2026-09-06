// Время строго по IANA-зоне из данных (объект, организация); зона браузера не используется.
// Календарный день в коде — ключ YYYY-MM-DD в нужной зоне, арифметика дней — через Date.UTC (без DST-сюрпризов).
export type DayKey = string;

const formatters = new Map<string, Intl.DateTimeFormat>();
function formatter(tz: string, opts: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const key = tz + JSON.stringify(opts);
  let f = formatters.get(key);
  if (!f) {
    f = new Intl.DateTimeFormat("ru-RU", { timeZone: tz, ...opts });
    formatters.set(key, f);
  }
  return f;
}

export interface ZonedParts { y: number; m: number; d: number; hh: number; mm: number }

export function zonedParts(at: Date | string | number, tz: string): ZonedParts {
  const parts = formatter(tz, { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date(at));
  const get = (type: string) => Number(parts.find((p) => p.type === type)?.value ?? "0");
  return { y: get("year"), m: get("month"), d: get("day"), hh: get("hour") % 24, mm: get("minute") };
}

const pad = (n: number) => String(n).padStart(2, "0");
export function keyOf(y: number, m: number, d: number): DayKey { return `${y}-${pad(m)}-${pad(d)}`; }
export function dayKey(at: Date | string | number, tz: string): DayKey { const p = zonedParts(at, tz); return keyOf(p.y, p.m, p.d); }
export function todayKey(tz: string): DayKey { return dayKey(Date.now(), tz); }
export function keyParts(key: DayKey): { y: number; m: number; d: number } {
  const [y, m, d] = key.split("-").map(Number);
  return { y, m, d };
}
function utcOf(key: DayKey): number { const { y, m, d } = keyParts(key); return Date.UTC(y, m - 1, d); }
export function addDaysKey(key: DayKey, n: number): DayKey { const t = new Date(utcOf(key) + n * 86400000); return keyOf(t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate()); }
export function diffDays(a: DayKey, b: DayKey): number { return Math.round((utcOf(a) - utcOf(b)) / 86400000); }
export function keyWeekday(key: DayKey): number { return new Date(utcOf(key)).getUTCDay(); } // 0 = воскресенье
export function monthKey(key: DayKey): DayKey { const { y, m } = keyParts(key); return keyOf(y, m, 1); }
export function addMonthsKey(key: DayKey, n: number): DayKey { const { y, m } = keyParts(key); const t = new Date(Date.UTC(y, m - 1 + n, 1)); return keyOf(t.getUTCFullYear(), t.getUTCMonth() + 1, 1); }
export function daysInMonth(key: DayKey): number { const { y, m } = keyParts(key); return new Date(Date.UTC(y, m, 0)).getUTCDate(); }
export function timeHM(at: Date | string | number, tz: string): string { const p = zonedParts(at, tz); return `${pad(p.hh)}:${pad(p.mm)}`; }
export function hourIn(at: Date | string | number, tz: string): number { return zonedParts(at, tz).hh; }
export function compareKeys(a: DayKey, b: DayKey): number { return a < b ? -1 : a > b ? 1 : 0; }
