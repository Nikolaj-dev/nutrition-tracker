from datetime import date, timedelta

from app.core.timeutil import KCAL_PER_KG_FAT, num
from app.schemas.nutrition import default_water


def zone_for(eaten: float, target: int) -> str:
    if target <= 0:
        return "over" if eaten > 0 else "deficit"
    if eaten > target:
        return "over"
    remaining_ratio = (target - eaten) / target
    if remaining_ratio < 0.15:
        return "warning"
    return "deficit"


def in_norm(calories: float, corridor_min: int, target: int) -> bool:
    return corridor_min <= calories <= target


def entry_water(entry) -> float:
    water = getattr(entry, "water_ml", None)
    if water is not None:
        return float(water)
    return default_water(entry.entry_type, entry.grams_est, entry.protein, entry.fat, entry.carbs, getattr(entry, "fiber", 0) or 0)


def summarize(entries: list, calorie_target: int, maintenance_calories: int, water_extra_ml: int = 0) -> dict:
    calories = sum(entry.calories for entry in entries)
    drinks = sum(entry_water(entry) for entry in entries)
    return {
        "total_calories": num(calories),
        "total_calories_dev": num(sum(getattr(entry, "calories_dev", 0) or 0 for entry in entries)),
        "total_protein": num(sum(entry.protein for entry in entries)),
        "total_fat": num(sum(entry.fat for entry in entries)),
        "total_carbs": num(sum(entry.carbs for entry in entries)),
        "total_fiber": num(sum(getattr(entry, "fiber", 0) or 0 for entry in entries)),
        "drinks_ml": num(drinks),
        "water_extra_ml": int(water_extra_ml),
        "total_liquid_ml": num(drinks + water_extra_ml),
        "deficit_vs_target": num(calorie_target - calories),
        "deficit_vs_maintenance": num(maintenance_calories - calories),
    }


def streak_until(calories_by_day: dict[date, float], end: date, corridor_min: int, target: int, today: date | None = None) -> int:
    """Green days in a row ending at `end`; an unfinished today below the corridor doesn't break the chain yet."""
    count = 0
    day = end
    if end == today and calories_by_day.get(end, 0) < corridor_min:
        day -= timedelta(days=1)
    while day in calories_by_day and in_norm(calories_by_day[day], corridor_min, target):
        count += 1
        day -= timedelta(days=1)
    return count


def best_streak(calories_by_day: dict[date, float], corridor_min: int, target: int) -> int:
    best = run = 0
    previous: date | None = None
    for day in sorted(day for day, calories in calories_by_day.items() if in_norm(calories, corridor_min, target)):
        run = run + 1 if previous is not None and day - previous == timedelta(days=1) else 1
        best = max(best, run)
        previous = day
    return best


def build_history(start: date, days: int, rows_by_day: dict, water_by_day: dict, settings) -> dict:
    target = settings.daily_calorie_target
    corridor_min = settings.calorie_corridor_min
    points = []
    logged: list[dict] = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        group = rows_by_day.get(day, [])
        totals = summarize(group, target, settings.maintenance_calories, water_by_day.get(day, 0))
        calories = float(totals["total_calories"])
        point = {
            "date": day.isoformat(),
            "calories": totals["total_calories"],
            "calories_dev": totals["total_calories_dev"],
            "protein": totals["total_protein"],
            "fat": totals["total_fat"],
            "carbs": totals["total_carbs"],
            "fiber": totals["total_fiber"],
            "liquid_ml": totals["total_liquid_ml"],
            "target": target,
            "in_deficit": calories <= target,
            "in_norm": in_norm(calories, corridor_min, target),
            "logged": bool(group),
        }
        points.append(point)
        if group:
            logged.append(point)

    if logged:
        average = sum(point["calories"] for point in logged) / len(logged)
        cumulative = sum(target - point["calories"] for point in logged)
        green = sum(1 for point in logged if point["in_deficit"]) / len(logged) * 100
    else:
        average = cumulative = green = 0

    return {
        "days": days,
        "target": target,
        "calorie_corridor_min": corridor_min,
        "water_target_ml": settings.daily_water_target_ml,
        "points": points,
        "average_calories": num(average),
        "norm_days": sum(1 for point in points if point["in_norm"]),
        "cumulative_dev": num(sum(point["calories_dev"] for point in points)),
        "cumulative_deficit_kcal": num(cumulative),
        "fat_equivalent_kg": num(cumulative / KCAL_PER_KG_FAT),
        "green_days_percent": num(green),
        "logged_days": len(logged),
    }
