from datetime import date, timedelta

from app.core.timeutil import KCAL_PER_KG_FAT, num


def zone_for(eaten: float, target: int) -> str:
    if target <= 0:
        return "over" if eaten > 0 else "deficit"
    if eaten > target:
        return "over"
    remaining_ratio = (target - eaten) / target
    if remaining_ratio < 0.15:
        return "warning"
    return "deficit"


def summarize(entries: list, calorie_target: int, maintenance_calories: int) -> dict:
    calories = sum(entry.calories for entry in entries)
    protein = sum(entry.protein for entry in entries)
    fat = sum(entry.fat for entry in entries)
    carbs = sum(entry.carbs for entry in entries)
    liquid = sum(entry.grams_est for entry in entries if entry.entry_type == "drink")
    return {
        "total_calories": num(calories),
        "total_protein": num(protein),
        "total_fat": num(fat),
        "total_carbs": num(carbs),
        "total_liquid_ml": num(liquid),
        "deficit_vs_target": num(calorie_target - calories),
        "deficit_vs_maintenance": num(maintenance_calories - calories),
    }


def build_history(start: date, days: int, rows_by_day: dict, target: int, water_target: int) -> dict:
    points = []
    logged_calories: list[float] = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        group = rows_by_day.get(day, [])
        calories = sum(entry.calories for entry in group)
        liquid = sum(entry.grams_est for entry in group if entry.entry_type == "drink")
        points.append(
            {
                "date": day.isoformat(),
                "calories": num(calories),
                "target": target,
                "in_deficit": calories <= target,
                "liquid_ml": num(liquid),
            }
        )
        if group:
            logged_calories.append(calories)

    if logged_calories:
        average = sum(logged_calories) / len(logged_calories)
        cumulative = sum(target - calories for calories in logged_calories)
        green = sum(1 for calories in logged_calories if calories <= target) / len(logged_calories) * 100
    else:
        average = 0
        cumulative = 0
        green = 0

    return {
        "days": days,
        "target": target,
        "water_target_ml": water_target,
        "points": points,
        "average_calories": num(average),
        "cumulative_deficit_kcal": num(cumulative),
        "fat_equivalent_kg": num(cumulative / KCAL_PER_KG_FAT),
        "green_days_percent": num(green),
        "logged_days": len(logged_calories),
    }
