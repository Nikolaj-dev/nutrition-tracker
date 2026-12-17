import day0 from "./fixtures/day-0.json";
import day1 from "./fixtures/day-1.json";
import day2 from "./fixtures/day-2.json";
import day3 from "./fixtures/day-3.json";
import day4 from "./fixtures/day-4.json";
import day5 from "./fixtures/day-5.json";
import day6 from "./fixtures/day-6.json";
import settingsFixture from "./fixtures/settings.json";
import { shiftDate, todayKey } from "../format";
import type { Dashboard, Entry, EntryDraft, EntryType, History, Product, Settings, Zone } from "../types";

const WEEK_EPOCH = "2026-12-17";
const KCAL_PER_KG_FAT = 7700;

export type FixtureItem = {
  time: string;
  n: number;
  entry_type: EntryType;
  item_name: string;
  amount_text: string;
  grams_est: number;
  calories: number;
  protein: number;
  fat: number;
  carbs: number;
  photo?: string;
};

const WEEK_FILES = [day0, day1, day2, day3, day4, day5, day6] as FixtureItem[][];

function daysBetween(start: string, end: string): number {
  const [startYear, startMonth, startDay] = start.split("-").map(Number);
  const [endYear, endMonth, endDay] = end.split("-").map(Number);
  const startUtc = Date.UTC(startYear, startMonth - 1, startDay);
  const endUtc = Date.UTC(endYear, endMonth - 1, endDay);
  return Math.round((endUtc - startUtc) / 86400000);
}

export function weekStartKey(day: string): string {
  const index = Math.floor(daysBetween(WEEK_EPOCH, day) / 7);
  return shiftDate(WEEK_EPOCH, index * 7);
}

function zoneFor(eaten: number, target: number): Zone {
  if (target <= 0) return eaten > 0 ? "over" : "deficit";
  if (eaten > target) return "over";
  if ((target - eaten) / target < 0.15) return "warning";
  return "deficit";
}

function entryNumber(id: string): number {
  const match = id.match(/_(\d+)$/);
  return match ? Number(match[1]) : 0;
}

function stamp(day: string, item: FixtureItem): Entry {
  const clock = item.time.replaceAll(":", "-");
  return {
    id: `${day}_${clock}_${item.n}`,
    recorded_at: `${day}T${item.time}+05:00`,
    consumed_date: day,
    entry_type: item.entry_type,
    item_name: item.item_name,
    amount_text: item.amount_text,
    grams_est: item.grams_est,
    calories: item.calories,
    protein: item.protein,
    fat: item.fat,
    carbs: item.carbs,
    photo_file_id: item.photo ? `dev:${item.photo}` : null,
  };
}

export function buildDemoEntries(today = todayKey()): Entry[] {
  const start = weekStartKey(today);
  return WEEK_FILES.flatMap((items, offset) => items.map((item) => stamp(shiftDate(start, offset), item)));
}

export function buildSettings(updatedAt = new Date().toISOString()): Settings {
  return { ...settingsFixture, updated_at: updatedAt };
}

function totals(entries: Entry[]) {
  return entries.reduce(
    (sum, entry) => ({
      calories: sum.calories + entry.calories,
      protein: sum.protein + entry.protein,
      fat: sum.fat + entry.fat,
      carbs: sum.carbs + entry.carbs,
      liquid: sum.liquid + (entry.entry_type === "drink" ? entry.grams_est : 0),
    }),
    { calories: 0, protein: 0, fat: 0, carbs: 0, liquid: 0 },
  );
}

export function dashboardFor(entries: Entry[], settings: Settings, date: string): Dashboard {
  const dayEntries = entries
    .filter((entry) => entry.consumed_date === date)
    .sort((left, right) => right.recorded_at.localeCompare(left.recorded_at) || entryNumber(right.id) - entryNumber(left.id) || right.id.localeCompare(left.id));
  const sum = totals(dayEntries);
  const target = settings.daily_calorie_target;
  const water = settings.daily_water_target_ml;
  return {
    date,
    eaten_calories: sum.calories,
    remaining_calories: target - sum.calories,
    percent: target ? (sum.calories / target) * 100 : 0,
    zone: zoneFor(sum.calories, target),
    targets: settings,
    protein: sum.protein,
    fat: sum.fat,
    carbs: sum.carbs,
    liquid_ml: sum.liquid,
    liquid_percent: water ? (sum.liquid / water) * 100 : 0,
    entries: dayEntries,
  };
}

export function historyFor(entries: Entry[], settings: Settings, days: 7 | 30): History {
  const today = todayKey();
  const start = days === 7 ? weekStartKey(today) : shiftDate(today, -(days - 1));
  const points = Array.from({ length: days }, (_, offset) => {
    const date = shiftDate(start, offset);
    const sum = totals(entries.filter((entry) => entry.consumed_date === date));
    const hasEntries = entries.some((entry) => entry.consumed_date === date);
    return { date, sum, hasEntries };
  });
  const logged = points.filter((point) => point.hasEntries);
  const cumulative = logged.reduce((sum, point) => sum + (settings.daily_calorie_target - point.sum.calories), 0);
  const green = logged.filter((point) => point.sum.calories <= settings.daily_calorie_target).length;
  return {
    days,
    target: settings.daily_calorie_target,
    water_target_ml: settings.daily_water_target_ml,
    points: points.map((point) => ({
      date: point.date,
      calories: point.sum.calories,
      target: settings.daily_calorie_target,
      in_deficit: point.sum.calories <= settings.daily_calorie_target,
      liquid_ml: point.sum.liquid,
    })),
    average_calories: logged.length ? logged.reduce((sum, point) => sum + point.sum.calories, 0) / logged.length : 0,
    cumulative_deficit_kcal: cumulative,
    fat_equivalent_kg: cumulative / KCAL_PER_KG_FAT,
    green_days_percent: logged.length ? (green / logged.length) * 100 : 0,
    logged_days: logged.length,
  };
}

export function nextEntryId(entries: Entry[], day: string, time: string): string {
  const base = `${day}_${time.replaceAll(":", "-")}`;
  if (!entries.some((entry) => entry.id === base || entry.id.startsWith(`${base}_`))) return base;
  let number = 2;
  while (entries.some((entry) => entry.id === `${base}_${number}`)) number += 1;
  return `${base}_${number}`;
}

export function entryFromDraft(entries: Entry[], draft: EntryDraft): Entry {
  const now = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Qyzylorda",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  })
    .format(new Date())
    .replace(/\u202f/g, "");
  const id = nextEntryId(entries, draft.consumed_date, now);
  return {
    id,
    recorded_at: `${draft.consumed_date}T${now}+05:00`,
    consumed_date: draft.consumed_date,
    entry_type: draft.entry_type,
    item_name: draft.item_name,
    amount_text: draft.amount_text,
    grams_est: draft.grams_est,
    calories: draft.calories,
    protein: draft.protein,
    fat: draft.fat,
    carbs: draft.carbs,
    photo_file_id: [...entries].reverse().find((entry) => entry.item_name === draft.item_name && entry.photo_file_id)?.photo_file_id ?? null,
  };
}

export function productsFor(entries: Entry[]): Product[] {
  const groups = new Map<string, Entry[]>();
  for (const entry of entries) {
    const key = `${entry.entry_type}\0${entry.item_name}`;
    const list = groups.get(key);
    if (list) list.push(entry);
    else groups.set(key, [entry]);
  }
  const products = [...groups.values()].map((rows) => {
    const ordered = [...rows].sort((left, right) => left.recorded_at.localeCompare(right.recorded_at) || left.id.localeCompare(right.id));
    const latest = ordered[ordered.length - 1];
    const grams = ordered.reduce((sum, entry) => sum + entry.grams_est, 0);
    const per100 = grams > 0
      ? {
          calories: (ordered.reduce((sum, entry) => sum + entry.calories, 0) / grams) * 100,
          protein: (ordered.reduce((sum, entry) => sum + entry.protein, 0) / grams) * 100,
          fat: (ordered.reduce((sum, entry) => sum + entry.fat, 0) / grams) * 100,
          carbs: (ordered.reduce((sum, entry) => sum + entry.carbs, 0) / grams) * 100,
        }
      : null;
    return {
      item_name: latest.item_name,
      entry_type: latest.entry_type,
      times_eaten: ordered.length,
      photo_file_id: [...ordered].reverse().find((entry) => entry.photo_file_id)?.photo_file_id ?? null,
      per_100: per100,
      latest: {
        amount_text: latest.amount_text,
        grams_est: latest.grams_est,
        calories: latest.calories,
        protein: latest.protein,
        fat: latest.fat,
        carbs: latest.carbs,
      },
    };
  });
  products.sort((left, right) => right.times_eaten - left.times_eaten || left.item_name.localeCompare(right.item_name, "ru"));
  return products;
}
