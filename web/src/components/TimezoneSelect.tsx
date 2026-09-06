import type { ChangeEvent } from "react";

/** Часовые пояса России со смещением от UTC и городами: объект выбирает пояс из списка, а не пишет название (ADR 0016). */
export const RU_TIMEZONES: { id: string; offset: string; cities: string }[] = [
  { id: "Europe/Kaliningrad", offset: "UTC+2", cities: "Калининград" },
  { id: "Europe/Moscow", offset: "UTC+3", cities: "Москва, Санкт-Петербург, Казань, Краснодар" },
  { id: "Europe/Samara", offset: "UTC+4", cities: "Самара, Ижевск, Ульяновск, Астрахань" },
  { id: "Asia/Yekaterinburg", offset: "UTC+5", cities: "Екатеринбург, Тюмень, Пермь, Сургут, Ханты-Мансийск" },
  { id: "Asia/Omsk", offset: "UTC+6", cities: "Омск" },
  { id: "Asia/Novosibirsk", offset: "UTC+7", cities: "Новосибирск, Барнаул, Томск, Кемерово" },
  { id: "Asia/Krasnoyarsk", offset: "UTC+7", cities: "Красноярск, Норильск, Абакан" },
  { id: "Asia/Irkutsk", offset: "UTC+8", cities: "Иркутск, Улан-Удэ" },
  { id: "Asia/Yakutsk", offset: "UTC+9", cities: "Якутск, Чита, Благовещенск" },
  { id: "Asia/Vladivostok", offset: "UTC+10", cities: "Владивосток, Хабаровск" },
  { id: "Asia/Magadan", offset: "UTC+11", cities: "Магадан, Южно-Сахалинск" },
  { id: "Asia/Kamchatka", offset: "UTC+12", cities: "Петропавловск-Камчатский, Анадырь" },
];

/** «UTC+5 · Екатеринбург» для списков и карточек; неизвестная зона показывается как есть. */
export function timezoneLabel(id: string): string {
  const zone = RU_TIMEZONES.find((z) => z.id === id);
  return zone ? `${zone.offset} · ${zone.cities.split(",")[0]}` : id;
}

export function TimezoneSelect({ value, onChange, name, required }: { value: string; onChange: (event: ChangeEvent<HTMLSelectElement>) => void; name?: string; required?: boolean }) {
  const known = RU_TIMEZONES.some((z) => z.id === value);
  return (
    <select value={value} onChange={onChange} name={name} required={required}>
      {!known && value && <option value={value}>{value}</option>}
      {RU_TIMEZONES.map((z) => (
        <option key={z.id} value={z.id}>{z.offset} · {z.cities}</option>
      ))}
    </select>
  );
}
