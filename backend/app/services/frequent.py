from collections.abc import Iterable
from typing import Any

from app.core.timeutil import num

NUMBER_FIELDS = ("grams_est", "calories", "calories_dev", "protein", "fat", "carbs", "fiber")


def food_key(name: str, amount_text: str) -> str:
    return f"{' '.join(name.lower().split())}|{' '.join(amount_text.lower().split())}"


def frequent_foods(entries_newest_first: Iterable[Any], saved_presets: Iterable[Any], limit: int) -> list[dict]:
    """Unique foods from the journal with their latest values; saved presets are excluded."""
    saved = {food_key(preset.name, preset.amount_text or "") for preset in saved_presets}
    foods: dict[str, dict] = {}
    for entry in entries_newest_first:
        key = food_key(entry.item_name, entry.amount_text or "")
        if key in saved:
            continue
        food = foods.get(key)
        if food is None:
            foods[key] = {
                "key": key,
                "name": entry.item_name,
                "entry_type": entry.entry_type,
                "amount_text": entry.amount_text or "",
                **{field: num(getattr(entry, field) or 0) for field in NUMBER_FIELDS},
                "uses": 1,
                "last_date": entry.consumed_date.isoformat(),
            }
        else:
            food["uses"] += 1
    # Insertion order is newest first and the sort is stable, so ties stay ordered by recency.
    return sorted(foods.values(), key=lambda food: -food["uses"])[:limit]
