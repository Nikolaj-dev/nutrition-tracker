import { hpColor } from "./format";

export const ACHIEVEMENTS = [
  { n: 1, title: "День 1: Первый баланс", desc: "1 день в коридоре нормы" },
  { n: 2, title: "День 2: Двойной дозор", desc: "2 дня подряд в норме" },
  { n: 3, title: "День 3: Ритм AnemoBook", desc: "3 дня подряд в норме" },
  { n: 4, title: "День 4: Железный баланс", desc: "4 дня подряд в норме" },
];

export function heroLevel(streak: number): number {
  return Math.max(1, Math.floor(streak / 2) + 1);
}

export function heroRank(streak: number): string {
  return streak >= 4 ? "Хранитель" : "Путник";
}

export function achievementsDone(streak: number): number {
  return ACHIEVEMENTS.filter((item) => streak >= item.n).length;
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
