from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import now_tz, today_in_zone
from app.db.models import NutritionEntry, Preset, SyncLog, UserSettings, WaterLog, WeightLog
from app.schemas.nutrition import EntryIn
from app.services import norms
from app.services.ids import entry_id_base, entry_sort_key, id_prefix_pattern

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
    value = await session.scalar(select(func.count()).select_from(NutritionEntry))
    return int(value or 0)


async def entries_for_date(session: AsyncSession, day: date) -> list[NutritionEntry]:
    rows = await session.scalars(select(NutritionEntry).where(NutritionEntry.consumed_date == day))
    return sorted(rows, key=entry_sort_key)


async def entries_between(session: AsyncSession, start: date, end: date) -> list[NutritionEntry]:
    rows = await session.scalars(
        select(NutritionEntry).where(NutritionEntry.consumed_date >= start, NutritionEntry.consumed_date <= end)
    )
    return list(rows)


async def calories_by_day(session: AsyncSession, start: date, end: date) -> dict[date, float]:
    rows = await session.execute(
        select(NutritionEntry.consumed_date, func.sum(NutritionEntry.calories))
        .where(NutritionEntry.consumed_date >= start, NutritionEntry.consumed_date <= end)
        .group_by(NutritionEntry.consumed_date)
    )
    return {day: float(total or 0) for day, total in rows}


async def taken_ids_for(session: AsyncSession, entries: list[EntryIn]) -> set[str]:
    taken: set[str] = set()
    for base in {entry_id_base(entry.recorded_at) for entry in entries if entry.id is None}:
        rows = await session.scalars(
            select(NutritionEntry.id).where(NutritionEntry.id.like(id_prefix_pattern(base), escape="\\"))
        )
        taken.update(rows)
    return taken


async def match_existing_ids(session: AsyncSession, entries: list[EntryIn]) -> None:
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
        twin = next((candidate for candidate in sorted(candidates) if candidate not in claimed), None)
        if twin is not None:
            entry.id = twin
            claimed.add(twin)


async def upsert_entry(session: AsyncSession, entry: EntryIn, raw: dict) -> None:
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


async def water_extra(session: AsyncSession, day: date) -> int:
    row = await session.get(WaterLog, day)
    return row.extra_ml if row else 0


async def water_between(session: AsyncSession, start: date, end: date) -> dict[date, int]:
    rows = await session.scalars(select(WaterLog).where(WaterLog.day >= start, WaterLog.day <= end))
    return {row.day: row.extra_ml for row in rows}


async def add_water(session: AsyncSession, day: date, delta_ml: int) -> None:
    """One atomic statement, so two quick taps can't both try to create the day's row."""
    statement = pg_insert(WaterLog).values(day=day, extra_ml=max(0, delta_ml), updated_at=now_tz())
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[WaterLog.day],
            set_={"extra_ml": func.greatest(0, WaterLog.extra_ml + delta_ml), "updated_at": statement.excluded.updated_at},
        )
    )
    await session.execute(delete(WaterLog).where(WaterLog.day == day, WaterLog.extra_ml <= 0))


async def weight_on(session: AsyncSession, day: date) -> float | None:
    row = await session.get(WeightLog, day)
    return row.weight_kg if row else None


async def all_weights(session: AsyncSession) -> list[WeightLog]:
    rows = await session.scalars(select(WeightLog).order_by(WeightLog.day))
    return list(rows)


async def sync_current_weight(session: AsyncSession) -> bool:
    """Takes the latest weigh-in and recomputes the norms from it; True when the norms changed."""
    latest = await session.scalar(select(WeightLog).order_by(WeightLog.day.desc()).limit(1))
    settings = await ensure_settings(session)
    if latest is not None:
        settings.current_weight_kg = latest.weight_kg
    changed = norms.apply(settings, today_in_zone())
    settings.updated_at = now_tz()
    return changed


async def all_presets(session: AsyncSession) -> list[Preset]:
    rows = await session.scalars(select(Preset).order_by(Preset.created_at.desc(), Preset.id.desc()))
    return list(rows)


async def dates_with_data(session: AsyncSession) -> set[date]:
    days = set(await session.scalars(select(NutritionEntry.consumed_date).distinct()))
    days.update(await session.scalars(select(WaterLog.day)))
    days.update(await session.scalars(select(WeightLog.day)))
    return days


async def add_log(session: AsyncSession, sync_type: str, status: str, items_processed: int, details: str) -> None:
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
    return await session.scalar(
        select(SyncLog)
        .where(SyncLog.sync_type.in_(sync_types))
        .order_by(SyncLog.created_at.desc(), SyncLog.id.desc())
        .limit(1)
    )


async def recent_logs(session: AsyncSession, limit: int = 5) -> list[SyncLog]:
    rows = await session.scalars(select(SyncLog).order_by(SyncLog.created_at.desc(), SyncLog.id.desc()).limit(limit))
    return list(rows)
