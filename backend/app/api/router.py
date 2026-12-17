from datetime import date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import ZONE, as_zone, iso_seconds, now_tz, num, today_in_zone
from app.db.models import NutritionEntry, SyncLog, UserSettings
from app.db.session import get_session
from app.schemas.nutrition import EntryCreate, InboxEntry, SettingsPatch
from app.services.backup import canonical_entry
from app.services.calculator import build_history, summarize, zone_for
from app.services.ids import allocate_entry_id, entry_id_base
from app.services.repository import (
    count_entries,
    entries_between,
    entries_for_date,
    ensure_settings,
    latest_log,
    recent_logs,
    taken_ids,
    upsert_entry,
)

router = APIRouter()


def settings_payload(row: UserSettings) -> dict:
    return {
        "daily_calorie_target": row.daily_calorie_target,
        "maintenance_calories": row.maintenance_calories,
        "daily_water_target_ml": row.daily_water_target_ml,
        "current_weight_kg": num(row.current_weight_kg),
        "updated_at": iso_seconds(row.updated_at),
    }


def log_payload(row: SyncLog) -> dict:
    return {
        "id": row.id,
        "sync_type": row.sync_type,
        "status": row.status,
        "items_processed": row.items_processed,
        "details": row.details or "",
        "created_at": iso_seconds(row.created_at),
    }


@router.get("/dashboard/today")
async def dashboard_today(
    day: Annotated[date | None, Query(alias="date")] = None,
    session: AsyncSession = Depends(get_session),
):
    selected = day or today_in_zone()
    settings = await ensure_settings(session)
    rows = await entries_for_date(session, selected)
    summary = summarize(rows, settings.daily_calorie_target, settings.maintenance_calories)
    eaten = float(summary["total_calories"])
    liquid = float(summary["total_liquid_ml"])
    target = settings.daily_calorie_target
    water_target = settings.daily_water_target_ml
    return {
        "date": selected.isoformat(),
        "eaten_calories": summary["total_calories"],
        "remaining_calories": summary["deficit_vs_target"],
        "percent": num((eaten / target * 100) if target else 0),
        "zone": zone_for(eaten, target),
        "targets": settings_payload(settings),
        "protein": summary["total_protein"],
        "fat": summary["total_fat"],
        "carbs": summary["total_carbs"],
        "liquid_ml": summary["total_liquid_ml"],
        "liquid_percent": num((liquid / water_target * 100) if water_target else 0),
        "entries": [canonical_entry(row) for row in rows],
    }


@router.get("/analytics/history")
async def analytics_history(days: int = 7, session: AsyncSession = Depends(get_session)):
    if days not in (7, 30):
        raise HTTPException(status_code=422, detail="days должен быть 7 или 30")
    settings = await ensure_settings(session)
    end = today_in_zone()
    start = end - timedelta(days=days - 1)
    grouped: dict = {}
    for row in await entries_between(session, start, end):
        grouped.setdefault(row.consumed_date, []).append(row)
    return build_history(start, days, grouped, settings.daily_calorie_target, settings.daily_water_target_ml)


@router.get("/settings")
async def get_settings_row(session: AsyncSession = Depends(get_session)):
    return settings_payload(await ensure_settings(session))


@router.patch("/settings")
async def patch_settings(body: SettingsPatch, session: AsyncSession = Depends(get_session)):
    row = await ensure_settings(session)
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(row, key, value)
    row.updated_at = now_tz()
    await session.commit()
    await session.refresh(row)
    return settings_payload(row)


@router.post("/entries", status_code=201)
async def create_entry(body: EntryCreate, request: Request, session: AsyncSession = Depends(get_session)):
    recorded = as_recorded(body)
    consumed = body.consumed_date or recorded.date()
    if recorded.date() != consumed:
        recorded = datetime.combine(consumed, recorded.time(), tzinfo=ZONE)
    base = entry_id_base(recorded)
    entry_id = allocate_entry_id(recorded, await taken_ids(session, base))
    raw = {
        "id": entry_id,
        "recorded_at": iso_seconds(recorded),
        "consumed_date": consumed.isoformat(),
        "entry_type": body.entry_type,
        "item_name": body.item_name,
        "amount_text": body.amount_text,
        "grams_est": body.grams_est,
        "calories": body.calories,
        "protein": body.protein,
        "fat": body.fat,
        "carbs": body.carbs,
    }
    await upsert_entry(session, InboxEntry.model_validate(raw), raw)
    await session.commit()
    await request.app.state.sync.push_dates([consumed])
    return raw


@router.delete("/entries/{entry_id}", status_code=204)
async def delete_entry(entry_id: str, request: Request, session: AsyncSession = Depends(get_session)):
    row = await session.get(NutritionEntry, entry_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Запись не найдена")
    consumed = row.consumed_date
    await session.delete(row)
    await session.commit()
    await request.app.state.sync.push_dates([consumed])
    return Response(status_code=204)


@router.post("/sync/now")
async def sync_now(request: Request):
    result = await request.app.state.sync.sync_inbox("manual_inbox", push_today=True)
    return {"status": result.status, "items_processed": result.items_processed, "details": result.details}


@router.post("/sync/restore-all")
async def restore_all(request: Request):
    result = await request.app.state.sync.restore_all()
    return {"status": result.status, "items_processed": result.items_processed, "details": result.details}


@router.get("/sync/status")
async def sync_status(session: AsyncSession = Depends(get_session)):
    last_sync = await latest_log(session, ["scheduled_inbox", "manual_inbox"])
    last_backup = await latest_log(session, ["backup_push"])
    logs = await recent_logs(session, 5)
    return {
        "last_sync_at": iso_seconds(last_sync.created_at) if last_sync else None,
        "last_sync_status": last_sync.status if last_sync else None,
        "last_backup_at": iso_seconds(last_backup.created_at) if last_backup else None,
        "last_backup_status": last_backup.status if last_backup else None,
        "entries_count": await count_entries(session),
        "recent_logs": [log_payload(row) for row in logs],
    }


def as_recorded(body: EntryCreate) -> datetime:
    if body.recorded_at is None:
        return now_tz().replace(microsecond=0)
    return as_zone(body.recorded_at).replace(microsecond=0)
