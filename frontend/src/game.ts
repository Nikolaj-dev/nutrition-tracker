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

/** daysLabel — «1 день / 3 дня / 5 дней» для стрика и ачивок. Склоняет по остатку от 10 и 100. */
export function daysLabel(days: number): string {
  const ones = days % 10;
  const lastTwo = days % 100;
  if (ones === 1 && lastTwo !== 11) return `${days} день`;
  if (ones >= 2 && ones <= 4 && (lastTwo < 12 || lastTwo > 14)) return `${days} дня`;
  return `${days} дней`;
}

/** achievement — карточка дня стрика: титул, эмодзи и уровень. Вехи вроде недели и месяца получают особый значок. */
export function achievement(dayNumber: number): Achievement {
  const tier = TIERS[Math.min(TIERS.length - 1, Math.floor(((dayNumber - 1) * TIERS.length) / ACHIEVEMENT_COUNT))];
  const milestone = MILESTONES[dayNumber];
  const desc = `${daysLabel(dayNumber)} подряд в зелёной зоне`;
  if (milestone) return { n: dayNumber, title: `День ${dayNumber} · ${milestone.span}`, desc, emoji: milestone.emoji, major: true, tier };
  return { n: dayNumber, title: `День ${dayNumber}`, desc, emoji: "✦", major: false, tier };
}

export const ACHIEVEMENTS: Achievement[] = Array.from({ length: ACHIEVEMENT_COUNT }, (_, index) => achievement(index + 1));

/** unlockedCount — сколько ачивок открыто по лучшему стрику, не больше 365. */
export function unlockedCount(best: number): number {
  return Math.min(ACHIEVEMENT_COUNT, Math.max(0, best));
}

/** nextMilestone — текущая и следующая веха стрика для полоски прогресса. На 365 днях возвращает null. */
export function nextMilestone(streak: number): { from: number; to: number } | null {
  const to = MILESTONE_DAYS.find((day) => day > streak);
  if (to === undefined) return null;
  const from = [...MILESTONE_DAYS].reverse().find((day) => day <= streak) ?? 0;
  return { from, to };
}

/** heroLevel — уровень героя в шапке журнала: равен числу открытых ачивок, минимум 1. */
export function heroLevel(best: number): number {
  return Math.max(1, unlockedCount(best));
}

/** heroRank — звание по текущему стрику («Путник», «Следопыт»…). Берёт первое звание, чей порог уже достигнут. */
export function heroRank(streak: number): string {
  return RANKS.find(([from]) => streak >= from)?.[1] ?? "Путник";
}

export type CalorieZone = "none" | "under" | "norm" | "over";

/** calorieZone — зона дня в календаре аналитики: пусто, недобор, норма или перебор относительно коридора HP. */
export function calorieZone(hp: number, corridorMin: number, limit: number): CalorieZone {
  if (hp <= 0) return "none";
  if (limit > 0 && hp > limit) return "over";
  return hp >= corridorMin ? "norm" : "under";
}

/** balanceColor — цвет HP на кольце и столбиках: бордовый при переборе, иначе палитра hpColor по доле от лимита. */
export function balanceColor(hp: number, kcal: number, corridorMin = kcal * 0.9): string {
  if (kcal > 0 && hp > kcal) return OVER_COLOR;
  return hpColor(kcal > 0 ? hp / kcal : 0, kcal > 0 ? corridorMin / kcal : 1);
}
