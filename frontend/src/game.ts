import { OVER_COLOR, hpColor } from "./format";

export const ACHIEVEMENT_COUNT = 365;

export type Tier = { name: string; color: string };
export type Achievement = { n: number; title: string; desc: string; emoji: string; major: boolean; tier: Tier };

const TIERS: Tier[] = [
  { name: "Медь", color: "#c27c4e" },
  { name: "Бронза", color: "#b9935a" },
  { name: "Серебро", color: "#c3ccd8" },
  { name: "Золото", color: "#e5b832" },
  { name: "Мифрил", color: "#7fd6e8" },
];

// Days of a streak worth a highlight; the label says the span in plain words.
const MILESTONES: Record<number, { emoji: string; span: string }> = {
  1: { emoji: "🌱", span: "первый день" },
  3: { emoji: "🔥", span: "3 дня" },
  5: { emoji: "✋", span: "5 дней" },
  7: { emoji: "🗓️", span: "неделя" },
  14: { emoji: "🛡️", span: "две недели" },
  30: { emoji: "🌙", span: "месяц" },
  60: { emoji: "⚔️", span: "два месяца" },
  90: { emoji: "🍂", span: "три месяца" },
  120: { emoji: "💎", span: "четыре месяца" },
  180: { emoji: "👑", span: "полгода" },
  365: { emoji: "🌀", span: "год" },
};

export const MILESTONE_DAYS = Object.keys(MILESTONES).map(Number);

const RANKS: [number, string][] = [
  [365, "Легенда"],
  [180, "Чемпион"],
  [120, "Архонт"],
  [90, "Магистр"],
  [60, "Хранитель"],
  [30, "Рыцарь баланса"],
  [14, "Страж"],
  [7, "Следопыт"],
  [3, "Искатель"],
  [0, "Путник"],
];

export function daysLabel(n: number): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return `${n} день`;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${n} дня`;
  return `${n} дней`;
}

export function achievement(n: number): Achievement {
  const tier = TIERS[Math.min(TIERS.length - 1, Math.floor(((n - 1) * TIERS.length) / ACHIEVEMENT_COUNT))];
  const milestone = MILESTONES[n];
  const desc = `${daysLabel(n)} подряд в зелёной зоне`;
  if (milestone) return { n, title: `День ${n} · ${milestone.span}`, desc, emoji: milestone.emoji, major: true, tier };
  return { n, title: `День ${n}`, desc, emoji: "✦", major: false, tier };
}

export const ACHIEVEMENTS: Achievement[] = Array.from({ length: ACHIEVEMENT_COUNT }, (_, index) => achievement(index + 1));

export function unlockedCount(best: number): number {
  return Math.min(ACHIEVEMENT_COUNT, Math.max(0, best));
}

export function nextMilestone(streak: number): { from: number; to: number } | null {
  const to = MILESTONE_DAYS.find((day) => day > streak);
  if (to === undefined) return null;
  const from = [...MILESTONE_DAYS].reverse().find((day) => day <= streak) ?? 0;
  return { from, to };
}

export function heroLevel(best: number): number {
  return Math.max(1, unlockedCount(best));
}

export function heroRank(streak: number): string {
  return RANKS.find(([from]) => streak >= from)?.[1] ?? "Путник";
}

export type CalorieZone = "none" | "under" | "norm" | "over";

export function calorieZone(hp: number, corridorMin: number, limit: number): CalorieZone {
  if (hp <= 0) return "none";
  if (limit > 0 && hp > limit) return "over";
  return hp >= corridorMin ? "norm" : "under";
}

export function balanceColor(hp: number, kcal: number, corridorMin = kcal * 0.9): string {
  if (kcal > 0 && hp > kcal) return OVER_COLOR;
  return hpColor(kcal > 0 ? hp / kcal : 0, kcal > 0 ? corridorMin / kcal : 1);
}
