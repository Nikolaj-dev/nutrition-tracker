"""Сборка JSON дневного зеркала и документов бэкапа из строк базы."""

from datetime import date, datetime

from app.core.timeutil import iso_seconds, month_cluster, num, week_cluster
from app.services.calculator import entry_water, summarize
from app.services.ids import entry_sort_key

BACKUP_VERSION = "2.1"
TARGET_KEYS = (
    "daily_calorie_target",
    "calorie_corridor_min",
    "maintenance_calories",
    "daily_water_target_ml",
    "protein_target_g",
    "fat_target_g",
    "carbs_target_g",
    "fiber_target_g",
)


def canonical_entry(entry) -> dict:
    """Запись журнала в формате импорта. Этим же видом запись уходит в API и в зеркало дня."""
    return {
        "id": entry.id,
        "recorded_at": iso_seconds(entry.recorded_at),
        "consumed_date": entry.consumed_date.isoformat(),
        "entry_type": entry.entry_type,
        "item_name": entry.item_name,
        "amount_text": entry.amount_text,
        "grams_est": num(entry.grams_est),
        "calories": num(entry.calories),
        "calories_dev": num(getattr(entry, "calories_dev", 0) or 0),
        "protein": num(entry.protein),
        "fat": num(entry.fat),
        "carbs": num(entry.carbs),
        "fiber": num(getattr(entry, "fiber", 0) or 0),
        "water_ml": num(entry_water(entry)),
    }


def targets_of(settings) -> dict:
    """Только нормы, без веса. Кладутся в зеркало дня, чтобы видеть, от каких целей считался день."""
    return {key: getattr(settings, key) for key in TARGET_KEYS}


def settings_document(settings) -> dict:
    """Цели и текущий вес для общего документа бэкапа."""
    return {**targets_of(settings), "current_weight_kg": num(settings.current_weight_kg)}


def preset_document(preset) -> dict:
    """Блюдо меню в JSON для списка, бэкапа и добавления в журнал."""
    return {
        "name": preset.name,
        "entry_type": preset.entry_type,
        "amount_text": preset.amount_text,
        "grams_est": num(preset.grams_est),
        "calories": num(preset.calories),
        "calories_dev": num(preset.calories_dev),
        "protein": num(preset.protein),
        "fat": num(preset.fat),
        "carbs": num(preset.carbs),
        "fiber": num(preset.fiber),
        "water_ml": num(preset.water_ml) if getattr(preset, "water_ml", None) is not None else None,
    }


def build_daily_backup(
    day: date,
    entries: list,
    settings,
    generated_at: datetime,
    water_extra_ml: int = 0,
    weight_kg: float | None = None,
) -> dict:
    """Полное зеркало дня: записи, вода, вес, цели и посчитанные итоги."""
    ordered = sorted(entries, key=entry_sort_key)
    return {
        "backup_version": BACKUP_VERSION,
        "generated_at": iso_seconds(generated_at),
        "date": day.isoformat(),
        "month_cluster": month_cluster(day),
        "week_cluster": week_cluster(day),
        "targets": targets_of(settings),
        "summary": summarize(ordered, settings.daily_calorie_target, settings.maintenance_calories, water_extra_ml),
        "water_extra_ml": int(water_extra_ml),
        "weight_kg": num(weight_kg) if weight_kg is not None else None,
        "entries": [canonical_entry(entry) for entry in ordered],
    }
