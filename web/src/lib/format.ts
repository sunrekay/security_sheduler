// Подписи дат и длительностей по-русски. Все функции с параметром tz считают в переданной IANA-зоне.
import { addDaysKey, dayKey, diffDays, keyParts, keyWeekday, todayKey, timeHM as tzTimeHM, zonedParts, type DayKey } from "./tz";

export const WEEKDAYS = ["вс", "пн", "вт", "ср", "чт", "пт", "сб"];
export const WEEKDAYS_FULL = ["воскресенье", "понедельник", "вторник", "среда", "четверг", "пятница", "суббота"];
export const MONTHS_SHORT = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
export const MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"];
export const MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];

export function plural(n: number, forms: [string, string, string]): string {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return forms[0];
  if (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) return forms[1];
  return forms[2];
}

/** «Сегодня», «Завтра», «пн, 8 сен» — день начала смены в зоне объекта относительно сегодняшнего дня в той же зоне. */
export function dayLabel(iso: string, tz: string): string {
  const key = dayKey(iso, tz);
  return keyLabel(key, todayKey(tz));
}
export function keyLabel(key: DayKey, today: DayKey): string {
  const off = diffDays(key, today);
  if (off === 0) return "Сегодня";
  if (off === 1) return "Завтра";
  if (off === -1) return "Вчера";
  const { m, d } = keyParts(key);
  return `${WEEKDAYS[keyWeekday(key)]}, ${d} ${MONTHS_SHORT[m - 1]}`;
}
export function keyTitle(key: DayKey, today: DayKey): string {
  const { m, d } = keyParts(key);
  const base = `${d} ${MONTHS_GEN[m - 1]}, ${WEEKDAYS_FULL[keyWeekday(key)]}`;
  const off = diffDays(key, today);
  if (off === 0) return `Сегодня, ${base}`;
  if (off === 1) return `Завтра, ${base}`;
  if (off === -1) return `Вчера, ${base}`;
  return base[0].toUpperCase() + base.slice(1);
}
export const timeHM = tzTimeHM;
export function span(startIso: string, endIso: string, tz: string): string { return `${tzTimeHM(startIso, tz)}–${tzTimeHM(endIso, tz)}`; }
export function hoursOf(minutes: number): string { const h = Math.round((minutes / 60) * 10) / 10; return Number.isInteger(h) ? String(h) : h.toFixed(1); }
export function durationMinutes(startIso: string, endIso: string): number { return Math.round((new Date(endIso).getTime() - new Date(startIso).getTime()) / 60000); }
export function hoursLabel(minutes: number): string { const h = Math.round(minutes / 60); return `${h} ${plural(h, ["час", "часа", "часов"])}`; }

/** Ночные минуты: часы с 22:00 до 06:00 по зоне объекта (ТК РФ), считаются поминутно по часам смены. */
export function nightMinutes(startIso: string, endIso: string, tz: string): number {
  const start = new Date(startIso).getTime(), end = new Date(endIso).getTime();
  let total = 0;
  for (let t = start; t < end; t += 60000 * 30) {
    const hh = zonedParts(t, tz).hh;
    if (hh >= 22 || hh < 6) total += Math.min(30, (end - t) / 60000);
  }
  return Math.round(total);
}
export function isNight(startIso: string, tz: string): boolean { const hh = zonedParts(startIso, tz).hh; return hh >= 18 || hh < 6; }

/** «через 3 ч 20 мин», «завтра в 08:00», «идёт до 20:00»: разность абсолютных моментов, подписи дня — в зоне объекта. */
export function countdown(startIso: string, endIso: string, tz: string, now = new Date()): string {
  const start = new Date(startIso), end = new Date(endIso);
  if (now >= start && now < end) return `идёт до ${tzTimeHM(endIso, tz)}`;
  if (now >= end) return "завершена";
  const ms = start.getTime() - now.getTime();
  const mins = Math.round(ms / 60000);
  if (mins < 60) return `через ${mins} ${plural(mins, ["минуту", "минуты", "минут"])}`;
  if (ms < 12 * 3600000) { const h = Math.floor(mins / 60), m = mins % 60; return `через ${h} ч${m ? ` ${m} мин` : ""}`; }
  const key = dayKey(startIso, tz), today = dayKey(now, tz);
  const off = diffDays(key, today);
  if (off === 0) return `сегодня в ${tzTimeHM(startIso, tz)}`;
  if (off === 1) return `завтра в ${tzTimeHM(startIso, tz)}`;
  const { m, d } = keyParts(key);
  return `${WEEKDAYS[keyWeekday(key)]}, ${d} ${MONTHS_SHORT[m - 1]} в ${tzTimeHM(startIso, tz)}`;
}
export function relative(iso: string, tz: string, now = new Date()): string {
  const mins = Math.round((now.getTime() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return "только что";
  if (mins < 60) return `${mins} мин назад`;
  const h = Math.floor(mins / 60);
  if (h < 24) return `${h} ч назад`;
  return dayLabel(iso, tz).toLowerCase();
}
export function initials(name: string): string { return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase() ?? "").join(""); }
export function monthName(key: DayKey): string { return MONTHS[keyParts(key).m - 1]; }
export { addDaysKey, dayKey, todayKey };
