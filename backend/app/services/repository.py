from datetime import date

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import as_zone, now_tz
from app.db.models import FoodPhoto, NutritionEntry, SyncLog, UserSettings
from app.schemas.nutrition import InboxEntry
from app.services.ids import entry_sort_key, id_prefix_pattern


async def ensure_settings(session: AsyncSession) -> UserSettings:
    row = await session.get(UserSettings, 1)
    if row is not None:
        return row
    row = UserSettings(
        id=1,
        daily_calorie_target=2100,
        maintenance_calories=2650,
        daily_water_target_ml=2500,
        current_weight_kg=95.0,
        updated_at=now_tz(),
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def count_entries(session: AsyncSession) -> int:
    value = await session.scalar(select(func.count()).select_from(NutritionEntry))
    return int(value or 0)


async def entries_for_date(session: AsyncSession, day: date) -> list[NutritionEntry]:
    rows = await session.scalars(
        select(NutritionEntry)
        .where(NutritionEntry.consumed_date == day)
        .order_by(NutritionEntry.recorded_at, NutritionEntry.id)
    )
    return sorted(rows, key=entry_sort_key)


async def entries_between(session: AsyncSession, start: date, end: date) -> list[NutritionEntry]:
    rows = await session.scalars(
        select(NutritionEntry).where(NutritionEntry.consumed_date >= start, NutritionEntry.consumed_date <= end)
    )
    return list(rows)


async def taken_ids(session: AsyncSession, base: str) -> set[str]:
    rows = await session.scalars(
        select(NutritionEntry.id).where(NutritionEntry.id.like(id_prefix_pattern(base), escape="\\"))
    )
    return set(rows)


async def upsert_entry(session: AsyncSession, entry: InboxEntry, raw: dict) -> None:
    values = {
        "id": entry.id,
        "recorded_at": as_zone(entry.recorded_at),
        "consumed_date": entry.consumed_date,
        "entry_type": entry.entry_type,
        "item_name": entry.item_name,
        "amount_text": entry.amount_text,
        "grams_est": entry.grams_est,
        "calories": entry.calories,
        "protein": entry.protein,
        "fat": entry.fat,
        "carbs": entry.carbs,
        "photo_file_id": entry.photo_file_id,
        "raw_json": raw,
        "created_at": now_tz(),
    }
    statement = pg_insert(NutritionEntry).values(**values)
    excluded = statement.excluded
    statement = statement.on_conflict_do_update(
        index_elements=[NutritionEntry.id],
        set_={
            "recorded_at": excluded.recorded_at,
            "consumed_date": excluded.consumed_date,
            "entry_type": excluded.entry_type,
            "item_name": excluded.item_name,
            "amount_text": excluded.amount_text,
            "grams_est": excluded.grams_est,
            "calories": excluded.calories,
            "protein": excluded.protein,
            "fat": excluded.fat,
            "carbs": excluded.carbs,
            "photo_file_id": func.coalesce(excluded.photo_file_id, NutritionEntry.photo_file_id),
            "raw_json": excluded.raw_json,
        },
    )
    await session.execute(statement)


async def latest_photo_id(session: AsyncSession, item_name: str) -> str | None:
    return await session.scalar(
        select(NutritionEntry.photo_file_id)
        .where(NutritionEntry.item_name == item_name, NutritionEntry.photo_file_id.is_not(None))
        .order_by(NutritionEntry.recorded_at.desc(), NutritionEntry.id.desc())
        .limit(1)
    )


async def missing_photo_ids(session: AsyncSession) -> list[str]:
    stored = select(FoodPhoto.file_id)
    rows = await session.scalars(
        select(NutritionEntry.photo_file_id)
        .where(NutritionEntry.photo_file_id.is_not(None), NutritionEntry.photo_file_id.not_in(stored))
        .distinct()
    )
    return [row for row in rows if row]


async def save_photo(session: AsyncSession, file_id: str, mime_type: str, content: bytes) -> bool:
    if await session.get(FoodPhoto, file_id) is not None:
        return False
    session.add(FoodPhoto(file_id=file_id, mime_type=mime_type, content=content, created_at=now_tz()))
    return True


async def set_photo_for_item(session: AsyncSession, item_name: str, file_id: str) -> int:
    rows = await session.scalars(select(NutritionEntry).where(NutritionEntry.item_name == item_name))
    updated = 0
    for row in rows:
        if row.photo_file_id != file_id:
            row.photo_file_id = file_id
            updated += 1
    return updated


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
