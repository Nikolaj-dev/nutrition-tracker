import type { EntryType } from "./types";

export const ZONE = "Asia/Qyzylorda";

const ICONS: [string, string][] = [
  ["кофе", "☕"],
  ["чай", "🍵"],
  ["молок", "🥛"],
  ["кефир", "🥛"],
  ["сахар", "🧊"],
  ["вода", "💧"],
  ["тилапи", "🐟"],
  ["рыб", "🐟"],
  ["рис", "🍚"],
  ["том ям", "🍲"],
  ["суп", "🍲"],
  ["яйц", "🥚"],
  ["омлет", "🥚"],
  ["хлеб", "🍞"],
  ["сыр", "🧀"],
  ["кур", "🍗"],
  ["мяс", "🥩"],
  ["говяд", "🥩"],
  ["колбас", "🥓"],
  ["пицц", "🍕"],
  ["яблок", "🍎"],
  ["банан", "🍌"],
  ["салат", "🥗"],
  ["овсян", "🥣"],
  ["каш", "🥣"],
];

export function todayKey(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: ZONE, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
}

export function shiftDate(key: string, days: number): string {
  const [year, month, day] = key.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10);
}

export function shiftMonth(month: string, delta: number): string {
  const [year, number] = month.split("-").map(Number);
  const shifted = new Date(Date.UTC(year, number - 1 + delta, 1));
  return shifted.toISOString().slice(0, 7);
}

export function monthDays(month: string): string[] {
  const [year, number] = month.split("-").map(Number);
  const count = new Date(Date.UTC(year, number, 0)).getUTCDate();
  return Array.from({ length: count }, (_, index) => `${month}-${String(index + 1).padStart(2, "0")}`);
}

export function firstWeekday(month: string): number {
  const [year, number] = month.split("-").map(Number);
  return (new Date(Date.UTC(year, number - 1, 1)).getUTCDay() + 6) % 7;
}

export function formatTime(iso: string): string {
  return new Intl.DateTimeFormat("ru-RU", { timeZone: ZONE, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(iso));
}

const MONTHS_SHORT = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
const MONTHS_TITLE = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"];

export function dayMonth(key: string): string {
  return `${Number(key.slice(8, 10))} ${MONTHS_SHORT[Number(key.slice(5, 7)) - 1]}`;
}

export function dayRange(first: string, last: string): string {
  if (first.slice(0, 7) === last.slice(0, 7)) return `${Number(first.slice(8, 10))}–${dayMonth(last)}`;
  return `${dayMonth(first)} – ${dayMonth(last)}`;
}

export function monthTitle(month: string): string {
  return `${MONTHS_TITLE[Number(month.slice(5, 7)) - 1]} ${month.slice(0, 4)}`;
}

export function nowTimeInZone(): string {
  return formatTime(new Date().toISOString());
}

/** The zone has no DST, so the offset is constant. */
export function zonedIso(day: string, time: string): string {
  return `${day}T${time}:00+05:00`;
}

export function formatStamp(iso: string): string {
  return new Intl.DateTimeFormat("ru-RU", { timeZone: ZONE, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
}

export function ru(value: number, digits = 0): string {
  return value.toLocaleString("ru-RU", { maximumFractionDigits: digits });
}

export function hpColor(pct: number): string {
  if (pct < 0.45) return "#c94a3d";
  if (pct < 0.75) return "#e06a3b";
  if (pct < 0.92) return "#e5b832";
  return "#7be06c";
}

export function iconFor(name: string, type: EntryType): string {
  const lower = name.toLowerCase();
  const hit = ICONS.find(([key]) => lower.includes(key));
  if (hit) return hit[1];
  return type === "drink" ? "🥤" : "🍽️";
}

export function parseNumber(value: string): number {
  if (!value.trim()) return 0;
  const parsed = Number(value.replace(",", "."));
  if (!Number.isFinite(parsed) || parsed < 0) throw new Error("Числа должны быть нулём или больше");
  return parsed;
}

export function syncTypeLabel(syncType: string): string {
  const labels: Record<string, string> = {
    json_import: "Импорт JSON",
    manual_backup: "Ручной бэкап",
    scheduled_backup: "Плановый бэкап",
    backup_push: "Обновление зеркала",
    disaster_restore: "Восстановление из резервной базы",
    drive_restore: "Восстановление с Google Drive",
  };
  return labels[syncType] ?? syncType;
}
