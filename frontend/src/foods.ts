import { nowTimeInZone, todayKey, zonedIso } from "./format";
import type { EntryDraft, JournalFood, PresetDraft } from "./types";

export function toPreset(food: PresetDraft | JournalFood): PresetDraft {
  return {
    name: food.name,
    entry_type: food.entry_type,
    amount_text: food.amount_text,
    grams_est: food.grams_est,
    calories: food.calories,
    calories_dev: food.calories_dev,
    protein: food.protein,
    fat: food.fat,
    carbs: food.carbs,
    fiber: food.fiber,
    water_ml: food.water_ml ?? null,
  };
}

export function entryFromFood(food: PresetDraft, day: string): EntryDraft {
  const { name, ...rest } = toPreset(food);
  const time = day === todayKey() ? nowTimeInZone() : "12:00";
  return { ...rest, item_name: name, recorded_at: zonedIso(day, time), consumed_date: day };
}
