import { nowTimeInZone, todayKey, zonedIso } from "./format";
import type { DishDraft, EntryDraft, JournalFood } from "./types";

/** toDish — поля блюда меню из продукта журнала или черновика формы. Копирует КБЖУ и воду, без id и счётчика использований. */
export function toDish(food: DishDraft | JournalFood): DishDraft {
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

/** entryFromFood — черновик записи журнала из блюда или продукта на выбранный день. Для сегодня ставит текущее время, иначе 12:00. */
export function entryFromFood(food: DishDraft, day: string): EntryDraft {
  const { name, ...nutrition } = toDish(food);
  const time = day === todayKey() ? nowTimeInZone() : "12:00";
  return { ...nutrition, item_name: name, recorded_at: zonedIso(day, time), consumed_date: day };
}
