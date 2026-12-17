import type { Zone } from "./types";

export const ZONE = "Asia/Qyzylorda";

export function todayKey(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: ZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

export function shiftDate(key: string, days: number): string {
  const [year, month, day] = key.split("-").map(Number);
  const shifted = new Date(Date.UTC(year, month - 1, day + days));
  return shifted.toISOString().slice(0, 10);
}

export function formatDayLabel(key: string): string {
  const today = todayKey();
  const yesterday = shiftDate(today, -1);
  const pretty = new Intl.DateTimeFormat("ru-RU", {
    timeZone: ZONE,
    day: "numeric",
    month: "short",
  })
    .format(new Date(`${key}T12:00:00+05:00`))
    .replace(".", "");
  if (key === today) return `Сегодня, ${pretty}`;
  if (key === yesterday) return `Вчера, ${pretty}`;
  return pretty;
}

export function formatTime(iso: string): string {
  return new Intl.DateTimeFormat("ru-RU", {
    timeZone: ZONE,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  })
    .format(new Date(iso))
    .replace(/\u202f/g, "");
}

export function formatStamp(iso: string): string {
  return new Intl.DateTimeFormat("ru-RU", {
    timeZone: ZONE,
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

export function formatNumber(value: number, digits = 1): string {
  return value.toLocaleString("ru-RU", { maximumFractionDigits: digits });
}

export function macrosLabel(protein: number, fat: number, carbs: number): string {
  return `Б ${formatNumber(protein)} г · Ж ${formatNumber(fat)} г · У ${formatNumber(carbs)} г`;
}

export function photoSrc(fileId: string | null | undefined): string | null {
  if (!fileId) return null;
  if (fileId.startsWith("dev:")) return `/dev-photos/${encodeURIComponent(fileId.slice(4))}`;
  return `/api/photos/${encodeURIComponent(fileId)}`;
}

export function per100Label(entryType: "food" | "drink"): string {
  return entryType === "drink" ? "на 100 мл" : "на 100 г";
}

export function timesLabel(count: number): string {
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${count} раза`;
  return `${count} раз`;
}

export function zoneColor(zone: Zone): string {
  if (zone === "warning") return "#F59E0B";
  if (zone === "over") return "#EF4444";
  return "#10B981";
}

export function zoneLabel(zone: Zone): string {
  if (zone === "warning") return "близко к потолку";
  if (zone === "over") return "лимит превышен";
  return "в дефиците";
}

export function syncTypeLabel(syncType: string): string {
  const labels: Record<string, string> = {
    scheduled_inbox: "Плановая проверка Inbox",
    manual_inbox: "Ручная проверка Inbox",
    backup_push: "Выгрузка бэкапа",
    disaster_restore: "Восстановление из Backups",
    quick_entry: "Быстрый ввод",
  };
  return labels[syncType] ?? syncType;
}
