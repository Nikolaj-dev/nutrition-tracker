import { hpColor } from "./format";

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

// 73 phrases × 5 tiers = 365 unique names, one per day of an unbroken streak.
const PHRASES = [
  "Искра баланса", "Тропа равновесия", "Руна рассвета", "Печать умеренности", "Знак спокойствия", "Свиток порядка",
  "Компас меры", "Щит воли", "Ключ гармонии", "Перо летописца", "Фонарь дозора", "Чаша меры", "Кольцо выдержки",
  "Плащ странника", "Звезда пути", "Песочные часы", "Талисман ветра", "Кристалл ясности", "Посох терпения",
  "Страница хроники", "Медальон стойкости", "Огонь очага", "Тетива дисциплины", "Карта земель", "Корона рассудка",
  "Ветер перемен", "Лист анемона", "Камень основы", "Мост через бурю", "Светильник мудрости", "Клинок решимости",
  "Венец утра", "Шёпот ветра", "Сердце равновесия", "Росток привычки", "Голос разума", "Зеркало воли", "Крыло сокола",
  "Гимн режиму", "Тайна меры", "Отблеск зари", "Страж ворот", "Пламя упорства", "Узор судьбы", "Колокол полудня",
  "Летопись дней", "Вершина холма", "Родник силы", "Лунный серп", "Солнечный диск", "Гербовая печать", "Тихая гавань",
  "Путеводная нить", "Дыхание гор", "Северное сияние", "Янтарная капля", "Дубовый лист", "Звёздный ключ", "Верный курс",
  "Небесный свод", "Горный перевал", "Морской прилив", "Лесная тропа", "Полярная звезда", "Тихий рассвет",
  "Ясный горизонт", "Тёплый очаг", "Ровный пульс", "Спокойный шторм", "Мерный шаг", "Живой родник", "Вечный огонь",
  "Сила привычки",
];

const MILESTONES: Record<number, { title: string; emoji: string; span: string }> = {
  1: { title: "Первый баланс", emoji: "🌱", span: "Первый день" },
  3: { title: "Ритм AnemoBook", emoji: "🔥", span: "3 дня подряд" },
  5: { title: "Пять огней", emoji: "✋", span: "5 дней подряд" },
  7: { title: "Неделя равновесия", emoji: "🗓️", span: "Неделя подряд" },
  14: { title: "Две недели стойкости", emoji: "🛡️", span: "Две недели подряд" },
  30: { title: "Месяц дисциплины", emoji: "🌙", span: "Месяц подряд" },
  60: { title: "Два месяца силы", emoji: "⚔️", span: "Два месяца подряд" },
  90: { title: "Сезон баланса", emoji: "🍂", span: "Три месяца подряд" },
  120: { title: "Четыре месяца огранки", emoji: "💎", span: "Четыре месяца подряд" },
  180: { title: "Полгода гармонии", emoji: "👑", span: "Полгода подряд" },
  365: { title: "Легенда AnemoBook", emoji: "🌀", span: "Целый год подряд" },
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
  const tier = TIERS[Math.floor((n - 1) / PHRASES.length)];
  const milestone = MILESTONES[n];
  if (milestone) {
    return { n, title: milestone.title, desc: `${milestone.span} в зелёной зоне`, emoji: milestone.emoji, major: true, tier };
  }
  return { n, title: `${PHRASES[(n - 1) % PHRASES.length]} · ${tier.name}`, desc: `${daysLabel(n)} подряд в зелёной зоне`, emoji: "✦", major: false, tier };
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

export function balanceColor(hp: number, kcal: number): string {
  if (kcal > 0 && hp > kcal) return "#c94a3d";
  return hpColor(kcal > 0 ? hp / kcal : 0);
}
