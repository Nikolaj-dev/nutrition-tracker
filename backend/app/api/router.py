"""Основные маршруты журнала: день, аналитика, записи, вода, вес, меню и бэкапы."""

import json
import re
from datetime import date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timeutil import ZONE, as_zone, iso_seconds, now_tz, num, today_in_zone
from app.db.models import Dish, NutritionEntry, SyncLog, UserSettings, WeightLog
from app.db.session import dev_mode, get_session
from app.schemas.nutrition import DishApply, DishCreate, EntryCreate, EntryIn, SettingsPatch, WaterDelta, WeightIn
from app.services import catalog, meal_plan, norms
from app.services.backup import canonical_entry, dish_document
from app.services.calculator import best_streak, build_history, in_norm, streak_until, summarize, zone_for
from app.services.dev_seed import SEED_DAYS, reseed
from app.services.ids import allocate_entry_id
from app.services.repository import (
    add_water,
    all_dishes,
    all_weights,
    calories_by_day,
    count_entries,
    entries_between,
    entries_for_date,
    ensure_settings,
    forget_calorie_totals,
    latest_log,
    recent_logs,
    sync_current_weight,
    taken_ids_for,
    upsert_entry,
    water_between,
    water_extra,
)

router = APIRouter()
STARTED_AT = now_tz()

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_RESTORE_BYTES = 32 * 1024 * 1024
IMPORT_TYPES = ["json_import"]
BACKUP_TYPES = ["manual_backup", "scheduled_backup", "backup_push"]


def settings_payload(row: UserSettings) -> dict:
    """Цели и вес для ответа API, плюс пояснение, из чего посчитаны нормы."""
    return {
        "daily_calorie_target": row.daily_calorie_target,
        "calorie_corridor_min": row.calorie_corridor_min,
        "maintenance_calories": row.maintenance_calories,
        "daily_water_target_ml": row.daily_water_target_ml,
        "protein_target_g": row.protein_target_g,
        "fat_target_g": row.fat_target_g,
        "carbs_target_g": row.carbs_target_g,
        "fiber_target_g": row.fiber_target_g,
        "current_weight_kg": num(row.current_weight_kg),
        "updated_at": iso_seconds(row.updated_at),
        "basis": norms.basis(row, today_in_zone()),
    }


def log_payload(row: SyncLog) -> dict:
    """Одна операция бэкапа или импорта для истории в настройках."""
    return {
        "id": row.id,
        "sync_type": row.sync_type,
        "status": row.status,
        "items_processed": row.items_processed,
        "details": row.details or "",
        "created_at": iso_seconds(row.created_at),
    }


def dish_payload(row: Dish) -> dict:
    """Блюдо меню для списка в приложении."""
    return {"id": row.id, "section": "user", **dish_document(row)}


def plan_dish_payload(dish: dict) -> dict:
    """Блюдо из файла плана в том же виде, что и сохранённое блюдо меню."""
    return {key: dish[key] for key in ("id", "section", "name", "entry_type", "amount_text", "grams_est", "calories", "calories_dev", "protein", "fat", "carbs", "fiber", "water_ml")}


def mirror_of(request: Request):
    """Служба зеркал этого процесса: через неё запись уходит в резервную базу, Drive и GitHub."""
    return request.app.state.mirror


async def build_dashboard(session: AsyncSession, selected: date) -> dict:
    """Итоги выбранного дня для журнала: калории, макросы, вода, стрик и список записей."""
    settings = await ensure_settings(session)
    rows = await entries_for_date(session, selected)
    manual_water_ml = await water_extra(session, selected)
    summary = summarize(rows, settings.daily_calorie_target, settings.maintenance_calories, manual_water_ml)
    calories_eaten = float(summary["total_calories"])
    liquid_ml = float(summary["total_liquid_ml"])
    calorie_limit = settings.daily_calorie_target
    water_target = settings.daily_water_target_ml
    today = today_in_zone()
    calories_by_date = await calories_by_day(session, date.min, today)
    streak = streak_until(calories_by_date, selected, settings.calorie_corridor_min, calorie_limit, today)
    best = best_streak(calories_by_date, settings.calorie_corridor_min, calorie_limit)
    return {
        "date": selected.isoformat(),
        "targets": settings_payload(settings),
        "eaten_calories": summary["total_calories"],
        "calories_dev": summary["total_calories_dev"],
        "remaining_calories": summary["deficit_vs_target"],
        "percent": num((calories_eaten / calorie_limit * 100) if calorie_limit else 0),
        "zone": zone_for(calories_eaten, calorie_limit),
        "in_norm": in_norm(calories_eaten, settings.calorie_corridor_min, calorie_limit),
        "streak": streak,
        "best_streak": max(best, streak),
        "protein": summary["total_protein"],
        "fat": summary["total_fat"],
        "carbs": summary["total_carbs"],
        "fiber": summary["total_fiber"],
        "drinks_ml": summary["drinks_ml"],
        "water_extra_ml": summary["water_extra_ml"],
        "liquid_ml": summary["total_liquid_ml"],
        "liquid_percent": num((liquid_ml / water_target * 100) if water_target else 0),
        "entries": [canonical_entry(row) for row in rows],
    }


@router.get("/health")
async def health():
    """Проверка, что сервер жив. Без входа: её вызывает Docker и экран состояния сервера."""
    now = now_tz()
    return {
        "status": "ok",
        "started_at": iso_seconds(STARTED_AT),
        "uptime_s": int((now - STARTED_AT).total_seconds()),
        "server_time": iso_seconds(now),
    }


@router.get("/dashboard/today")
async def dashboard_today(
    day: Annotated[date | None, Query(alias="date")] = None,
    session: AsyncSession = Depends(get_session),
):
    """Журнал выбранного дня. Без даты отдаёт сегодня."""
    return await build_dashboard(session, day or today_in_zone())


@router.get("/analytics/history")
async def analytics_history(days: int = 7, session: AsyncSession = Depends(get_session)):
    """Аналитика за 7 или 30 дней: точки графика и сводка периода."""
    if days not in (7, 30):
        raise HTTPException(status_code=422, detail="days должен быть 7 или 30")
    settings = await ensure_settings(session)
    end = today_in_zone()
    start = end - timedelta(days=days - 1)
    entries_by_day: dict = {}
    for row in await entries_between(session, start, end):
        entries_by_day.setdefault(row.consumed_date, []).append(row)
    water_by_day = await water_between(session, start, end)
    return build_history(start, days, entries_by_day, water_by_day, settings)


@router.get("/analytics/month")
async def analytics_month(month: str, session: AsyncSession = Depends(get_session)):
    """Калории по дням месяца для календаря аналитики."""
    if not MONTH_RE.fullmatch(month):
        raise HTTPException(status_code=422, detail="month должен быть вида YYYY-MM")
    settings = await ensure_settings(session)
    year, month_number = (int(part) for part in month.split("-"))
    start = date(year, month_number, 1)
    end = date(year + month_number // 12, month_number % 12 + 1, 1) - timedelta(days=1)
    totals = await calories_by_day(session, start, end)
    return {
        "month": month,
        "days": [
            {
                "date": day.isoformat(),
                "calories": num(calories),
                "in_norm": in_norm(calories, settings.calorie_corridor_min, settings.daily_calorie_target),
            }
            for day, calories in sorted(totals.items())
        ],
    }


@router.get("/settings")
async def get_settings_row(session: AsyncSession = Depends(get_session)):
    """Текущие нормы и вес."""
    return settings_payload(await ensure_settings(session))


@router.patch("/settings")
async def patch_settings(body: SettingsPatch, request: Request, session: AsyncSession = Depends(get_session)):
    """Записывает вес замером за сегодня и пересчитывает нормы."""
    # Weight lives in the daily log: otherwise the midnight recalculation would put the last weigh-in back.
    day = today_in_zone()
    row = await session.get(WeightLog, day)
    if row is None:
        session.add(WeightLog(day=day, weight_kg=body.current_weight_kg, updated_at=now_tz()))
    else:
        row.weight_kg = body.current_weight_kg
        row.updated_at = now_tz()
    await session.flush()
    await sync_current_weight(session)
    await session.commit()
    settings = await ensure_settings(session)
    await mirror_of(request).push_dates([day])
    return settings_payload(settings)


@router.post("/entries/import")
async def import_entries(request: Request):
    """Импорт JSON с записями еды. При ошибке в любой записи ничего не сохраняется."""
    data = await request.body()
    if len(data) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=400, detail="Файл больше 5 МБ")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="Файл должен быть в кодировке UTF-8") from exc
    try:
        result = await mirror_of(request).import_text(text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "status": result.status,
        "items_processed": result.items_processed,
        "details": result.details,
        "dates": [day.isoformat() for day in result.dates],
        "backup_status": result.backup_status,
        "backup_details": result.backup_details,
    }


def entry_raw(body: EntryCreate, default_recorded: datetime) -> dict:
    """Собирает запись журнала: время, день и поля порции в том виде, в каком они хранятся."""
    recorded = as_zone(body.recorded_at or default_recorded).replace(microsecond=0)
    consumed = body.consumed_date or recorded.date()
    if recorded.date() != consumed:
        recorded = datetime.combine(consumed, recorded.time(), tzinfo=ZONE)
    raw = body.model_dump(mode="json", exclude={"recorded_at", "consumed_date"})
    if raw.get("client_id") is None:
        raw.pop("client_id", None)
    raw["recorded_at"] = iso_seconds(recorded)
    raw["consumed_date"] = consumed.isoformat()
    return raw


async def with_catalog_name(session: AsyncSession, body: EntryCreate) -> EntryCreate:
    """Подменяет название на каноническое из каталога, чтобы в журнале было одно имя продукта."""
    return body.model_copy(update={"item_name": await catalog.resolve(session, body.item_name, body.entry_type)})


async def create_entry_row(session: AsyncSession, body: EntryCreate) -> dict:
    """Создаёт запись. Повтор с тем же client_id из офлайн-очереди возвращает уже созданную запись."""
    if body.client_id:
        existing = await session.scalar(
            select(NutritionEntry).where(NutritionEntry.raw_json["client_id"].astext == body.client_id).limit(1)
        )
        if existing is not None:
            return canonical_entry(existing)
    body = await with_catalog_name(session, body)
    raw = entry_raw(body, now_tz())
    entry = EntryIn.model_validate(raw)
    entry.id = allocate_entry_id(entry.recorded_at, await taken_ids_for(session, [entry]))
    raw = {"id": entry.id, **raw, "water_ml": entry.water_ml}
    await upsert_entry(session, entry, raw)
    await session.commit()
    return raw


@router.post("/entries", status_code=201)
async def create_entry(body: EntryCreate, request: Request, session: AsyncSession = Depends(get_session)):
    """Записывает еду или напиток и обновляет зеркало этого дня."""
    raw = await create_entry_row(session, body)
    await mirror_of(request).push_dates([date.fromisoformat(raw["consumed_date"])])
    return raw


@router.put("/entries/{entry_id}")
async def update_entry(entry_id: str, body: EntryCreate, request: Request, session: AsyncSession = Depends(get_session)):
    """Переписывает запись. Если сменился день, обновляет зеркала обоих дней."""
    row = await session.get(NutritionEntry, entry_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Запись не найдена")
    previous_day = row.consumed_date
    raw = {"id": entry_id, **entry_raw(await with_catalog_name(session, body), row.recorded_at)}
    await upsert_entry(session, EntryIn.model_validate(raw), raw)
    await session.commit()
    await mirror_of(request).push_dates([previous_day, date.fromisoformat(raw["consumed_date"])])
    return raw


@router.delete("/entries/{entry_id}", status_code=204)
async def delete_entry(entry_id: str, request: Request, session: AsyncSession = Depends(get_session)):
    """Удаляет запись и обновляет зеркало её дня."""
    row = await session.get(NutritionEntry, entry_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Запись не найдена")
    consumed = row.consumed_date
    await session.delete(row)
    await session.commit()
    forget_calorie_totals()
    await mirror_of(request).push_dates([consumed])
    return Response(status_code=204)


@router.post("/water")
async def change_water(body: WaterDelta, request: Request, session: AsyncSession = Depends(get_session)):
    """Добавляет или снимает воду, налитую вручную, и отдаёт обновлённый день."""
    await add_water(session, body.date, body.delta_ml)
    await session.commit()
    await mirror_of(request).push_dates([body.date])
    return await build_dashboard(session, body.date)


@router.get("/weights")
async def list_weights(session: AsyncSession = Depends(get_session)):
    """Все замеры веса по дням для графика динамики."""
    return {"weights": [{"date": row.day.isoformat(), "weight_kg": num(row.weight_kg)} for row in await all_weights(session)]}


@router.put("/weights/{day}")
async def put_weight(day: date, body: WeightIn, request: Request, session: AsyncSession = Depends(get_session)):
    """Сохраняет замер за день. Последний замер становится текущим весом и пересчитывает нормы."""
    row = await session.get(WeightLog, day)
    if row is None:
        session.add(WeightLog(day=day, weight_kg=body.weight_kg, updated_at=now_tz()))
    else:
        row.weight_kg = body.weight_kg
        row.updated_at = now_tz()
    await session.flush()
    await sync_current_weight(session)
    await session.commit()
    await mirror_of(request).push_dates([day, today_in_zone()])
    return {"date": day.isoformat(), "weight_kg": num(body.weight_kg)}


@router.delete("/weights/{day}", status_code=204)
async def delete_weight(day: date, request: Request, session: AsyncSession = Depends(get_session)):
    """Удаляет замер и заново берёт текущий вес из оставшихся замеров."""
    row = await session.get(WeightLog, day)
    if row is None:
        raise HTTPException(status_code=404, detail="Замер не найден")
    await session.delete(row)
    await session.flush()
    await sync_current_weight(session)
    await session.commit()
    await mirror_of(request).push_dates([day, today_in_zone()])
    return Response(status_code=204)


@router.get("/menu")
async def list_menu(session: AsyncSession = Depends(get_session)):
    """Блюда меню и блюда из файла плана, которые можно добавить в журнал."""
    saved = [dish_payload(row) for row in await all_dishes(session)]
    planned = [plan_dish_payload(dish) for dish in await meal_plan.visible_dishes(session)]
    return {"dishes": saved + planned}


@router.post("/menu", status_code=201)
async def create_dish(body: DishCreate, request: Request, session: AsyncSession = Depends(get_session)):
    """Сохраняет новое блюдо меню."""
    row = Dish(**body.model_dump(), created_at=now_tz())
    session.add(row)
    await session.commit()
    await session.refresh(row)
    await mirror_of(request).push_dates([])
    return dish_payload(row)


@router.put("/menu/{dish_id}")
async def update_dish(dish_id: int, body: DishCreate, request: Request, session: AsyncSession = Depends(get_session)):
    """Обновляет сохранённое блюдо. Правка блюда из файла плана сохраняет свою копию."""
    if dish_id < 0:
        planned = meal_plan.dish_by_id(dish_id)
        if planned is None or planned["key"] in await meal_plan.hidden_keys(session):
            raise HTTPException(status_code=404, detail="Блюдо не найдено")
        row = Dish(**body.model_dump(), created_at=now_tz())
        session.add(row)
        await meal_plan.hide_dish(session, planned["key"])
        await session.commit()
        await session.refresh(row)
        await mirror_of(request).push_dates([])
        return dish_payload(row)
    row = await session.get(Dish, dish_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Блюдо не найдено")
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    await session.commit()
    await session.refresh(row)
    await mirror_of(request).push_dates([])
    return dish_payload(row)


@router.delete("/menu/{dish_id}", status_code=204)
async def delete_dish(dish_id: int, request: Request, session: AsyncSession = Depends(get_session)):
    """Удаляет блюдо меню. Блюдо из файла плана скрывается, сам файл не меняется. Записи журнала остаются."""
    if dish_id < 0:
        planned = meal_plan.dish_by_id(dish_id)
        if planned is None:
            raise HTTPException(status_code=404, detail="Блюдо не найдено")
        await meal_plan.hide_dish(session, planned["key"])
        await session.commit()
        await mirror_of(request).push_dates([])
        return Response(status_code=204)
    row = await session.get(Dish, dish_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Блюдо не найдено")
    await session.delete(row)
    await session.commit()
    await mirror_of(request).push_dates([])
    return Response(status_code=204)


@router.post("/menu/{dish_id}/apply", status_code=201)
async def apply_dish(dish_id: int, body: DishApply, request: Request, session: AsyncSession = Depends(get_session)):
    """Добавляет порцию блюда меню в журнал выбранного дня."""
    if dish_id < 0:
        planned = meal_plan.dish_by_id(dish_id)
        if planned is None or planned["key"] in await meal_plan.hidden_keys(session):
            raise HTTPException(status_code=404, detail="Блюдо не найдено")
        fields = plan_dish_payload(planned)
        fields.pop("id")
        fields.pop("section")
        fields["item_name"] = fields.pop("name")
        raw = await create_entry_row(session, EntryCreate(consumed_date=body.date, **fields))
        await mirror_of(request).push_dates([body.date])
        return raw
    row = await session.get(Dish, dish_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Блюдо не найдено")
    fields = dish_document(row)
    fields["item_name"] = fields.pop("name")
    raw = await create_entry_row(session, EntryCreate(consumed_date=body.date, **fields))
    await mirror_of(request).push_dates([body.date])
    return raw


@router.post("/dev/reset")
async def dev_reset():
    """Заново наполняет тестовую схему демо-данными. В обычном режиме недоступен."""
    if not dev_mode.get():
        raise HTTPException(status_code=400, detail="Пересоздать можно только тестовые данные в dev-режиме")
    count = await reseed()
    return {"status": "success", "items_processed": count, "details": f"Тестовые данные пересозданы: {count} записей за {SEED_DAYS} дней."}


@router.post("/sync/now")
async def sync_now(request: Request):
    """Сразу пишет все дни в резервную базу, Drive и GitHub."""
    result = await mirror_of(request).push_all("manual_backup")
    return {"status": result.status, "items_processed": result.items_processed, "details": result.details}


@router.post("/sync/restore-all")
async def restore_all(request: Request):
    """Восстанавливает основную базу из резервной."""
    result = await mirror_of(request).restore_all()
    return {"status": result.status, "items_processed": result.items_processed, "details": result.details}


@router.post("/sync/inbox")
async def sync_inbox(request: Request):
    """Забирает заметки Gemini из папки Drive и записывает их в журнал."""
    result = await mirror_of(request).import_inbox()
    return {"status": result.status, "items_processed": result.items_processed, "details": result.details}


@router.get("/sync/export")
async def export_full(request: Request):
    """Скачивает полный бэкап одним JSON-файлом."""
    document = await mirror_of(request).export_full()
    name = f"anemobook-{today_in_zone().isoformat()}.json"
    return JSONResponse(document, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/sync/restore-file")
async def restore_file(request: Request):
    """Восстанавливает данные из загруженного JSON. При ошибке текущие данные не трогает."""
    data = await request.body()
    if len(data) > MAX_RESTORE_BYTES:
        raise HTTPException(status_code=400, detail=f"Файл больше {MAX_RESTORE_BYTES // (1024 * 1024)} МБ")
    try:
        document = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Файл не прочитан как JSON в UTF-8 — данные не тронуты") from exc
    result = await mirror_of(request).restore_from_file(document)
    return {"status": result.status, "items_processed": result.items_processed, "details": result.details}


WIPE_CONFIRM = "удалить данные о питании"


@router.post("/sync/wipe-nutrition")
async def wipe_nutrition(body: dict, request: Request):
    """Стирает еду, воду, меню, чат и продукты везде, включая бэкапы. Отменить нельзя."""
    if body.get("confirm") != WIPE_CONFIRM:
        raise HTTPException(status_code=400, detail=f"Нужно подтверждение: confirm = «{WIPE_CONFIRM}»")
    result = await mirror_of(request).wipe_nutrition()
    return {"status": result.status, "items_processed": result.items_processed, "details": result.details}


@router.post("/sync/restore-drive")
async def restore_drive(request: Request):
    """Восстанавливает данные с Google Drive и пересобирает резервную базу."""
    result = await mirror_of(request).restore_from_drive()
    return {"status": result.status, "items_processed": result.items_processed, "details": result.details}


@router.post("/sync/restore-github")
async def restore_github(request: Request):
    """Восстанавливает данные с GitHub и пересобирает резервную базу."""
    result = await mirror_of(request).restore_from_github()
    return {"status": result.status, "items_processed": result.items_processed, "details": result.details}


@router.get("/sync/status")
async def sync_status(request: Request, session: AsyncSession = Depends(get_session)):
    """Состояние бэкапов для настроек: последний импорт, резервная база, Drive и GitHub."""
    last_import = await latest_log(session, IMPORT_TYPES)
    last_backup_log = await latest_log(session, BACKUP_TYPES)
    try:
        mirrored_days, last_backup_at = await mirror_of(request).mirror_stats()
        backup_available = True
    except Exception:
        mirrored_days, last_backup_at, backup_available = None, None, False
    backup_status = "success" if backup_available else "error"
    if last_backup_log and last_backup_log.status == "error":
        if last_backup_at is None or last_backup_log.created_at > last_backup_at:
            backup_status = "error"
    return {
        "last_import_at": iso_seconds(last_import.created_at) if last_import else None,
        "last_import_status": last_import.status if last_import else None,
        "last_backup_at": iso_seconds(last_backup_at) if last_backup_at else None,
        "last_backup_status": backup_status,
        "backup_available": backup_available,
        "mirrored_days": mirrored_days,
        "entries_count": await count_entries(session),
        "recent_logs": [log_payload(row) for row in await recent_logs(session, 5)],
        "drive": drive_payload(mirror_of(request).drive, mirror_of(request).inbox),
        "github": github_payload(mirror_of(request).github),
    }


def drive_payload(drive, inbox) -> dict:
    """Состояние очереди Drive и последней проверки инбокса."""
    inbox_state = {
        "checked_at": iso_seconds(inbox.checked_at) if inbox.checked_at else None,
        "error": inbox.error,
        "imported_total": inbox.imported_total,
    }
    if drive is None or not drive.enabled:
        return {"enabled": False, "last_success_at": None, "last_error": "", "pending_days": 0, "inbox": inbox_state}
    status = drive.status
    return {
        "enabled": True,
        "last_success_at": iso_seconds(status.last_success_at) if status.last_success_at else None,
        "last_error": status.last_error,
        "pending_days": status.pending_days,
        "inbox": inbox_state,
    }


def github_payload(github) -> dict:
    """Состояние очереди GitHub-бэкапа и имя закрытого репозитория."""
    if github is None or not github.enabled:
        return {"enabled": False, "last_success_at": None, "last_error": "", "pending_days": 0, "repo": ""}
    status = github.status
    return {
        "enabled": True,
        "last_success_at": iso_seconds(status.last_success_at) if status.last_success_at else None,
        "last_error": status.last_error,
        "pending_days": status.pending_days,
        "repo": get_settings().github_backup_repo,
    }
