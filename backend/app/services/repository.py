"""Чтение и запись журнала в основной базе.

Эти функции не считают итоги дня: они только достают записи, воду, вес и пресеты для API и бэкапа.
"""

from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import now_tz, today_in_zone
from app.db.models import NutritionEntry, Preset, SyncLog, UserSettings, WaterLog, WeightLog
from app.db.session import dev_mode
from app.schemas.nutrition import EntryIn
from app.services import norms
from app.services.ids import entry_id_base, entry_sort_key, id_prefix_pattern

# Суммы калорий по дням для стрика. Ключ — DEV или обычная схема. Сбрасывается после записи еды и смены норм.
_calorie_totals: dict[bool, tuple[date, dict[date, float]]] = {}

ENTRY_FIELDS = (
    "recorded_at",
    "consumed_date",
    "entry_type",
    "item_name",
    "amount_text",
    "grams_est",
    "calories",
    "calories_dev",
    "protein",
    "fat",
    "carbs",
    "fiber",
    "water_ml",
)


def default_settings() -> UserSettings:
    """Стартовые цели до первого пересчёта по весу."""
    return UserSettings(
        id=1,
        daily_calorie_target=2200,
        calorie_corridor_min=1900,
        maintenance_calories=2650,
        daily_water_target_ml=2100,
        protein_target_g=130,
        fat_target_g=65,
        carbs_target_g=210,
        fiber_target_g=30,
        current_weight_kg=95.0,
        updated_at=now_tz(),
    )


async def ensure_settings(session: AsyncSession) -> UserSettings:
    """Строка целей. Если её ещё нет, создаёт и сразу считает нормы."""
    row = await session.get(UserSettings, 1)
    if row is not None:
        return row
    row = default_settings()
    norms.apply(row, today_in_zone())
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def count_entries(session: AsyncSession) -> int:
    """Сколько записей в журнале. По нулю сервер понимает, что базу нужно восстановить."""
    value = await session.scalar(select(func.count()).select_from(NutritionEntry))
    return int(value or 0)


async def entries_for_date(session: AsyncSession, day: date) -> list[NutritionEntry]:
    """Записи одного дня по времени. Нужны журналу и дневному зеркалу."""
    rows = await session.scalars(select(NutritionEntry).where(NutritionEntry.consumed_date == day))
    return sorted(rows, key=entry_sort_key)


async def entries_between(session: AsyncSession, start: date, end: date) -> list[NutritionEntry]:
    """Записи диапазона дат для аналитики за 7 или 30 дней."""
    rows = await session.scalars(
        select(NutritionEntry).where(NutritionEntry.consumed_date >= start, NutritionEntry.consumed_date <= end)
    )
    return list(rows)


def forget_calorie_totals() -> None:
    """Сбрасывает сохранённые суммы калорий. Нужна после новой еды, удаления и пересчёта норм."""
    _calorie_totals.clear()


async def calories_by_day(session: AsyncSession, start: date, end: date) -> dict[date, float]:
    """Сумма калорий по дням. По ней считаются стрик, рекорд и календарь месяца."""
    # Полная история нужна дашборду на каждый запрос журнала. Пока записи не менялись, повторно её не считаем.
    if start <= date.min:
        cached = _calorie_totals.get(dev_mode.get())
        if cached is not None and cached[0] >= end:
            return {day: total for day, total in cached[1].items() if day <= end}
    rows = await session.execute(
        select(NutritionEntry.consumed_date, func.sum(NutritionEntry.calories))
        .where(NutritionEntry.consumed_date >= start, NutritionEntry.consumed_date <= end)
        .group_by(NutritionEntry.consumed_date)
    )
    totals = {day: float(total or 0) for day, total in rows}
    if start <= date.min:
        _calorie_totals[dev_mode.get()] = (end, totals)
    return totals


async def taken_ids_for(session: AsyncSession, entries: list[EntryIn]) -> set[str]:
    """Уже занятые id тех секунд, для которых импорт ещё не выдал id."""
    taken: set[str] = set()
    for base in {entry_id_base(entry.recorded_at) for entry in entries if entry.id is None}:
        rows = await session.scalars(
            select(NutritionEntry.id).where(NutritionEntry.id.like(id_prefix_pattern(base), escape="\\"))
        )
        taken.update(rows)
    return taken


async def match_existing_ids(session: AsyncSession, entries: list[EntryIn]) -> None:
    """Для записи без id ищет уже сохранённую с тем же временем, названием, типом и калориями, чтобы повторный импорт обновил её, а не создал дубль."""
    claimed = {entry.id for entry in entries if entry.id}
    for entry in entries:
        if entry.id is not None:
            continue
        candidates = await session.scalars(
            select(NutritionEntry.id).where(
                NutritionEntry.recorded_at == entry.recorded_at,
                NutritionEntry.item_name == entry.item_name,
                NutritionEntry.entry_type == entry.entry_type,
                NutritionEntry.calories == entry.calories,
            )
        )
        existing_id = next((candidate for candidate in sorted(candidates) if candidate not in claimed), None)
        if existing_id is not None:
            entry.id = existing_id
            claimed.add(existing_id)


async def upsert_entry(session: AsyncSession, entry: EntryIn, raw: dict) -> None:
    """Пишет запись или обновляет её по id. Так импорт и восстановление остаются идемпотентными."""
    values = {"id": entry.id, **{field: getattr(entry, field) for field in ENTRY_FIELDS}}
    values["raw_json"] = raw
    values["created_at"] = now_tz()
    statement = pg_insert(NutritionEntry).values(**values)
    excluded = statement.excluded
    statement = statement.on_conflict_do_update(
        index_elements=[NutritionEntry.id],
        set_={field: getattr(excluded, field) for field in (*ENTRY_FIELDS, "raw_json")},
    )
    await session.execute(statement)
    forget_calorie_totals()


async def water_extra(session: AsyncSession, day: date) -> int:
    """Миллилитры, долитые кнопками за день. Входят в гидратацию дашборда."""
    row = await session.get(WaterLog, day)
    return row.extra_ml if row else 0


async def water_between(session: AsyncSession, start: date, end: date) -> dict[date, int]:
    """Долитая вода по дням диапазона, для графика гидратации."""
    rows = await session.scalars(select(WaterLog).where(WaterLog.day >= start, WaterLog.day <= end))
    return {row.day: row.extra_ml for row in rows}


async def add_water(session: AsyncSession, day: date, delta_ml: int) -> None:
    """Меняет долитую воду одним запросом, чтобы два быстрых нажатия не спорили за создание строки дня."""
    statement = pg_insert(WaterLog).values(day=day, extra_ml=max(0, delta_ml), updated_at=now_tz())
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[WaterLog.day],
            set_={"extra_ml": func.greatest(0, WaterLog.extra_ml + delta_ml), "updated_at": statement.excluded.updated_at},
        )
    )
    await session.execute(delete(WaterLog).where(WaterLog.day == day, WaterLog.extra_ml <= 0))


async def weight_on(session: AsyncSession, day: date) -> float | None:
    """Вес, записанный в этот день, или пусто. Нужен дневному зеркалу."""
    row = await session.get(WeightLog, day)
    return row.weight_kg if row else None


async def all_weights(session: AsyncSession) -> list[WeightLog]:
    """Все замеры по датам. Нужны графику веса и поиску последнего замера."""
    rows = await session.scalars(select(WeightLog).order_by(WeightLog.day))
    return list(rows)


async def sync_current_weight(session: AsyncSession) -> bool:
    """Берёт последний замер веса и пересчитывает нормы. True, если нормы изменились."""
    latest = await session.scalar(select(WeightLog).order_by(WeightLog.day.desc()).limit(1))
    settings = await ensure_settings(session)
    if latest is not None:
        settings.current_weight_kg = latest.weight_kg
    changed = norms.apply(settings, today_in_zone())
    settings.updated_at = now_tz()
    if changed:
        forget_calorie_totals()
    return changed


async def all_presets(session: AsyncSession) -> list[Preset]:
    """Сохранённые пресеты, новые сверху. Нужны списку пресетов и бэкапу."""
    rows = await session.scalars(select(Preset).order_by(Preset.created_at.desc(), Preset.id.desc()))
    return list(rows)


async def dates_with_data(session: AsyncSession) -> set[date]:
    """Дни, где есть еда, долитая вода или вес. Только их имеет смысл класть в зеркало."""
    days = set(await session.scalars(select(NutritionEntry.consumed_date).distinct()))
    days.update(await session.scalars(select(WaterLog.day)))
    days.update(await session.scalars(select(WeightLog.day)))
    return days


async def add_log(session: AsyncSession, sync_type: str, status: str, items_processed: int, details: str) -> None:
    """Пишет итог импорта или бэкапа в историю операций."""
    session.add(
        SyncLog(
            sync_type=sync_type,
            status=status,
            items_processed=items_processed,
            details=details,
            created_at=now_tz(),
        )
    )
    await session.commit()


async def latest_log(session: AsyncSession, sync_types: list[str]) -> SyncLog | None:
    """Последняя операция из указанных типов. Нужна плитке состояния бэкапа."""
    return await session.scalar(
        select(SyncLog)
        .where(SyncLog.sync_type.in_(sync_types))
        .order_by(SyncLog.created_at.desc(), SyncLog.id.desc())
        .limit(1)
    )


async def recent_logs(session: AsyncSession, limit: int = 5) -> list[SyncLog]:
    """Последние операции для короткой истории в настройках."""
    rows = await session.scalars(select(SyncLog).order_by(SyncLog.created_at.desc(), SyncLog.id.desc()).limit(limit))
    return list(rows)
