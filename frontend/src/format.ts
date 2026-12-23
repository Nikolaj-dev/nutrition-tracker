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

/** todayKey — календарный день «сегодня» в зоне журнала (YYYY-MM-DD). Берётся через Intl, без локального часового пояса браузера. */
export function todayKey(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: ZONE, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
}

/** shiftDate — соседний день на вкладках «Журнал» и календарях. Сдвигает ключ YYYY-MM-DD на заданное число суток через UTC. */
export function shiftDate(key: string, days: number): string {
  const [year, month, day] = key.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10);
}

/** shiftMonth — соседний месяц в календаре аналитики и веса. Сдвигает ключ YYYY-MM на delta месяцев. */
export function shiftMonth(month: string, delta: number): string {
  const [year, monthNumber] = month.split("-").map(Number);
  const shifted = new Date(Date.UTC(year, monthNumber - 1 + delta, 1));
  return shifted.toISOString().slice(0, 7);
}

/** monthDays — все даты месяца YYYY-MM для сетки календаря. Собирает ключи от 1-го до последнего дня. */
export function monthDays(month: string): string[] {
  const [year, monthNumber] = month.split("-").map(Number);
  const dayCount = new Date(Date.UTC(year, monthNumber, 0)).getUTCDate();
  return Array.from({ length: dayCount }, (_, index) => `${month}-${String(index + 1).padStart(2, "0")}`);
}

/** firstWeekday — сколько пустых ячеек до 1-го числа (понедельник = 0). Нужно, чтобы календарь начинался с понедельника. */
export function firstWeekday(month: string): number {
  const [year, monthNumber] = month.split("-").map(Number);
  return (new Date(Date.UTC(year, monthNumber - 1, 1)).getUTCDay() + 6) % 7;
}

/** formatTime — время записи в журнале (ЧЧ:ММ) в зоне приложения. ISO-штамп переводится через Intl. */
export function formatTime(iso: string): string {
  return new Intl.DateTimeFormat("ru-RU", { timeZone: ZONE, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(iso));
}

const MONTHS_SHORT = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
const MONTHS_TITLE = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"];

/** dayMonth — короткая подпись дня в шапке журнала, например «17 дек». Берёт число и месяц из ключа YYYY-MM-DD. */
export function dayMonth(key: string): string {
  return `${Number(key.slice(8, 10))} ${MONTHS_SHORT[Number(key.slice(5, 7)) - 1]}`;
}

/** dayRange — подпись периода на графиках аналитики. Если месяц один, пишет «17–23 дек», иначе оба конца с месяцем. */
export function dayRange(first: string, last: string): string {
  if (first.slice(0, 7) === last.slice(0, 7)) return `${Number(first.slice(8, 10))}–${dayMonth(last)}`;
  return `${dayMonth(first)} – ${dayMonth(last)}`;
}

/** monthTitle — заголовок календаря, например «Декабрь 2026». Берёт месяц и год из ключа YYYY-MM. */
export function monthTitle(month: string): string {
  return `${MONTHS_TITLE[Number(month.slice(5, 7)) - 1]} ${month.slice(0, 4)}`;
}

/** nowTimeInZone — текущее время ЧЧ:ММ в зоне журнала. Подставляется в новую запись за сегодня. */
export function nowTimeInZone(): string {
  return formatTime(new Date().toISOString());
}

/** zonedIso — ISO-время записи для API из дня и ЧЧ:ММ. Зона без перехода на летнее время, поэтому смещение всегда +05:00. */
export function zonedIso(day: string, time: string): string {
  return `${day}T${time}:00+05:00`;
}

/** formatStamp — дата и время для настроек и журнала событий. Показывает день, короткий месяц и ЧЧ:ММ в зоне приложения. */
export function formatStamp(iso: string): string {
  return new Intl.DateTimeFormat("ru-RU", { timeZone: ZONE, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
}

/** ru — число на экране в русской локали. По умолчанию без дробной части, digits задаёт знаки после запятой. */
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

/** hpColor — цвет кольца HP и столбиков: красный → оранжевый → жёлтый → салат → светло-зелёный к началу коридора. Интерполирует палитру по доле pct от нормы. */
export function hpColor(pct: number, corridorStart = 0.9): string {
  const corridorProgress = Math.max(0, Math.min(1, corridorStart > 0 ? pct / corridorStart : 1));
  const upper = HP_PALETTE.findIndex(([stop]) => stop >= corridorProgress);
  if (upper <= 0) return rgb(HP_PALETTE[0][1]);
  const [startAt, from] = HP_PALETTE[upper - 1];
  const [endAt, to] = HP_PALETTE[upper];
  const blend = (corridorProgress - startAt) / (endAt - startAt);
  return rgb(from.map((channel, index) => channel + (to[index] - channel) * blend) as [number, number, number]);
}

/** rgb — собирает строку rgb(...) из тройки каналов. Округляет значения после интерполяции палитры HP. */
function rgb([red, green, blue]: [number, number, number]): string {
  return `rgb(${Math.round(red)}, ${Math.round(green)}, ${Math.round(blue)})`;
}

/** iconFor — эмодзи продукта в списке журнала и миниатюрах. Ищет подстроку в названии, иначе ставит значок еды или напитка. */
export function iconFor(name: string, type: EntryType): string {
  const lower = name.toLowerCase();
  const iconMatch = ICONS.find(([keyword]) => lower.includes(keyword));
  if (iconMatch) return iconMatch[1];
  return type === "drink" ? "🥤" : "🍽️";
}

/** parseNumber — разбирает число из поля формы (запятая тоже подходит). Пустая строка даёт 0, отрицательное или нечисло — ошибку. */
export function parseNumber(value: string): number {
  if (!value.trim()) return 0;
  const parsed = Number(value.replace(",", "."));
  if (!Number.isFinite(parsed) || parsed < 0) throw new Error("Числа должны быть нулём или больше");
  return parsed;
}

/** syncTypeLabel — русская подпись операции бэкапа в истории на вкладке «Настройки». Неизвестный код оставляет как есть. */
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
