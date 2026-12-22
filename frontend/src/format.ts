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

export const OVER_COLOR = "#9b1b30";
const HP_PALETTE: [number, [number, number, number]][] = [
  [0, [211, 47, 47]],
  [0.45, [245, 124, 0]],
  [0.7, [251, 192, 45]],
  [0.88, [156, 204, 101]],
  [1, [127, 224, 138]],
];

/** Colour of a point on the way to the corridor: red → orange → yellow → salad → light green at the corridor start. */
export function hpColor(pct: number, corridorStart = 0.9): string {
  const t = Math.max(0, Math.min(1, corridorStart > 0 ? pct / corridorStart : 1));
  const upper = HP_PALETTE.findIndex(([stop]) => stop >= t);
  if (upper <= 0) return rgb(HP_PALETTE[0][1]);
  const [startAt, from] = HP_PALETTE[upper - 1];
  const [endAt, to] = HP_PALETTE[upper];
  const k = (t - startAt) / (endAt - startAt);
  return rgb(from.map((value, index) => value + (to[index] - value) * k) as [number, number, number]);
}

function rgb([r, g, b]: [number, number, number]): string {
  return `rgb(${Math.round(r)}, ${Math.round(g)}, ${Math.round(b)})`;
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
    github_restore: "Восстановление с GitHub",
    file_restore: "Восстановление из файла",
    nutrition_wipe: "Очистка данных о питании",
  };
  return labels[syncType] ?? syncType;
}
