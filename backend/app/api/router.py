import asyncio
from datetime import date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import ValidationError
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import ZONE, as_zone, iso_seconds, now_tz, num, today_in_zone
from app.db.models import FoodPhoto, NutritionEntry, SyncLog, UserSettings
from app.db.session import get_session
from app.schemas.nutrition import EntryCreate, InboxEntry, InboxPaste, SettingsPatch
from app.services.gemini_parser import FoodText, GeminiNotConfigured, GeminiParseError, MealBatch, parse_food_text, transcribe_audio
from app.services.backup import canonical_entry
from app.services.calculator import build_history, summarize, zone_for
from app.services.ids import allocate_entry_id, entry_id_base
from app.services.media_images import MEDIA_FILENAME_RE, image_url_for, media_directory, media_mime
from app.services.photos import PHOTO_ID_RE, aggregate_products
from app.services.repository import (
    count_entries,
    entries_between,
    entries_for_date,
    ensure_settings,
    latest_log,
    latest_photo_id,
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
    rows = list(reversed(await entries_for_date(session, selected)))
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
        "entries": [_with_image(canonical_entry(row), row.item_name, row.photo_file_id) for row in rows],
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


@router.post("/entries/transcribe")
async def transcribe(request: Request):
    data = await request.body()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Запись слишком длинная")
    try:
        text = await asyncio.to_thread(transcribe_audio, data, request.headers.get("content-type", "audio/webm"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GeminiNotConfigured as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GeminiParseError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"text": text}


@router.post("/entries/parse")
async def parse_food(body: FoodText):
    try:
        entries = await asyncio.to_thread(parse_food_text, body.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GeminiNotConfigured as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GeminiParseError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"entries": entries}


@router.post("/entries/bulk")
async def bulk_entries(body: MealBatch, request: Request):
    try:
        entries = [InboxEntry.model_validate(item) for item in body.entries]
        result = await request.app.state.sync.save_confirmed(entries)
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first.get("loc", ()))
        message = str(first.get("msg", "проверьте поля"))
        detail = f"{location}: {message}" if location else message
        raise HTTPException(status_code=400, detail=f"Не удалось сохранить: {detail}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "status": result.status,
        "items_processed": result.items_processed,
        "details": result.details,
        "drive_status": result.drive_status,
        "drive_details": result.drive_details,
    }


@router.post("/entries/import")
async def import_entries(body: InboxPaste, request: Request):
    try:
        result = await request.app.state.sync.import_text(body.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": result.status, "items_processed": result.items_processed, "details": result.details}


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
    known_photo = await latest_photo_id(session, body.item_name)
    if known_photo:
        raw["photo_file_id"] = known_photo
    await upsert_entry(session, InboxEntry.model_validate(raw), raw)
    await session.commit()
    raw["image_url"] = image_url_for(body.item_name, known_photo)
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


@router.get("/products")
async def products(session: AsyncSession = Depends(get_session)):
    rows = await session.scalars(select(NutritionEntry))
    products = aggregate_products(list(rows))
    for product in products:
        product["image_url"] = image_url_for(product["item_name"], product["photo_file_id"])
    return {"products": products}


@router.get("/media/{filename}")
async def generated_media(filename: str):
    if not MEDIA_FILENAME_RE.fullmatch(filename):
        raise HTTPException(status_code=404, detail="Картинка не найдена")
    path = (media_directory() / filename).resolve()
    if path.parent != media_directory().resolve() or not path.is_file():
        raise HTTPException(status_code=404, detail="Картинка не найдена")
    return FileResponse(path, media_type=media_mime(path), headers={"Cache-Control": "private, max-age=86400"})


@router.get("/photos/{file_id}")
async def photo(file_id: str, session: AsyncSession = Depends(get_session)):
    if not PHOTO_ID_RE.fullmatch(file_id):
        raise HTTPException(status_code=404, detail="Фото не найдено")
    row = await session.get(FoodPhoto, file_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Фото не найдено")
    return Response(
        content=bytes(row.content),
        media_type=row.mime_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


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


def _with_image(payload: dict, item_name: str, photo_file_id: str | None) -> dict:
    payload["image_url"] = image_url_for(item_name, photo_file_id)
    return payload


def as_recorded(body: EntryCreate) -> datetime:
    if body.recorded_at is None:
        return now_tz().replace(microsecond=0)
    return as_zone(body.recorded_at).replace(microsecond=0)
