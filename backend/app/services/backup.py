import json
from datetime import date, datetime

from app.core.timeutil import iso_seconds, month_cluster, num, week_cluster
from app.services.ids import entry_sort_key
from app.services.calculator import summarize


def canonical_entry(entry) -> dict:
    payload = {
        "id": entry.id,
        "recorded_at": iso_seconds(entry.recorded_at),
        "consumed_date": entry.consumed_date.isoformat(),
        "entry_type": entry.entry_type,
        "item_name": entry.item_name,
        "amount_text": entry.amount_text,
        "grams_est": num(entry.grams_est),
        "calories": num(entry.calories),
        "protein": num(entry.protein),
        "fat": num(entry.fat),
        "carbs": num(entry.carbs),
    }
    photo_file_id = getattr(entry, "photo_file_id", None)
    if photo_file_id:
        payload["photo_file_id"] = photo_file_id
    return payload


def build_daily_backup(day: date, entries: list, settings, generated_at: datetime) -> dict:
    ordered = sorted(entries, key=entry_sort_key)
    summary = summarize(ordered, settings.daily_calorie_target, settings.maintenance_calories)
    return {
        "backup_version": "1.0",
        "generated_at": iso_seconds(generated_at),
        "date": day.isoformat(),
        "week_cluster": week_cluster(day),
        "targets": {
            "daily_calorie_target": settings.daily_calorie_target,
            "maintenance_calories": settings.maintenance_calories,
            "daily_water_target_ml": settings.daily_water_target_ml,
        },
        "summary": summary,
        "entries": [canonical_entry(entry) for entry in ordered],
    }


def dump_backup(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def backup_location(day: date) -> tuple[str, str, str]:
    return month_cluster(day), week_cluster(day), f"{day.isoformat()}.json"
