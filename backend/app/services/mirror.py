"""Зеркала дней: резервная база, Drive и GitHub. Отсюда же восстановление, экспорт и очистка."""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.timeutil import month_cluster, now_tz, week_cluster
from app.db.backup import BackupDocument, BackupSessionLocal, DailyMirror
from app.db.models import ChatMessage, Dish, NutritionEntry, Product, UserSettings, WaterLog, WeightLog
from app.db.session import SessionLocal, dev_mode
from app.schemas.nutrition import DishCreate, EntryIn
from app.services import catalog
from app.services.applog import error_details, log_event
from app.services.backup import TARGET_KEYS, build_daily_backup, dish_document, settings_document
from app.services.gdrive import DriveBackup, inbox_payload
from app.services.github_backup import GithubBackup
from app.services.json_import import assign_missing_ids, parse_entries
from app.services.repository import (
    add_log,
    all_dishes,
    dates_with_data,
    sync_current_weight,
    default_settings,
    ensure_settings,
    entries_for_date,
    forget_calorie_totals,
    match_existing_ids,
    taken_ids_for,
    upsert_entry,
    water_extra,
    weight_on,
)

logger = logging.getLogger(__name__)


@dataclass
class MirrorResult:
    """Итог операции бэкапа или импорта для ответа API и журнала синхронизации."""

    status: str
    items_processed: int
    details: str
    dates: list[date] = field(default_factory=list)
    backup_status: str = "success"
    backup_details: str = ""


DEV_BACKUP_SKIPPED = "Dev-режим: резервная база не используется."
FULL_FORMAT = "anemobook-full-backup"
FULL_VERSION = 1
FULL_DOCUMENTS = ("settings", "menu", "products", "photos")
SYNC_TITLES = {
    "json_import": "Импорт JSON",
    "manual_backup": "Ручной бэкап",
    "scheduled_backup": "Плановый бэкап",
    "backup_push": "Обновление зеркала",
    "disaster_restore": "Восстановление из резервной базы",
    "drive_restore": "Восстановление с Google Drive",
    "github_restore": "Восстановление с GitHub",
    "nutrition_wipe": "Очистка данных о питании",
    "file_restore": "Восстановление из файла",
}


def clip(text: str) -> str:
    """Сжимает текст операции до одной короткой строки журнала."""
    return " ".join(str(text).split())[:2000]


@dataclass
class InboxStatus:
    """Когда последний раз смотрели инбокс Drive, была ли ошибка и сколько записей уже забрали."""

    checked_at: datetime | None = None
    error: str = ""
    imported_total: int = 0
    reported: set[str] = field(default_factory=set)


class MirrorService:
    """Единственная точка, через которую журнал попадает в резервные копии."""

    def __init__(self, drive: DriveBackup | None = None, github: GithubBackup | None = None) -> None:
        """Связывает зеркала с очередями Drive и GitHub."""
        self.lock = asyncio.Lock()
        self.drive = drive
        self.github = github
        self.inbox = InboxStatus()

    async def _log(self, sync_type: str, status: str, items_processed: int, details: str) -> None:
        """Пишет итог операции в журнал синхронизации и в события приложения."""
        if not dev_mode.get():
            ok = status == "success"
            log_event("app", "info" if ok else "error", f"{SYNC_TITLES.get(sync_type, sync_type)}: {'готово' if ok else 'ошибка'}", clip(details), {"Обработано": items_processed})
        async with SessionLocal() as session:
            await add_log(session, sync_type, status, items_processed, clip(details))

    async def import_text(self, text: str) -> MirrorResult:
        """Разбирает JSON записей, сохраняет их и обновляет зеркала затронутых дней."""
        parsed = parse_entries(text)
        async with self.lock:
            async with SessionLocal() as session:
                await match_existing_ids(session, [entry for entry, _ in parsed])
                parsed = assign_missing_ids(parsed, await taken_ids_for(session, [entry for entry, _ in parsed]))
                for entry, raw in parsed:
                    entry.item_name = raw["item_name"] = await catalog.resolve(session, entry.item_name, entry.entry_type)
                    await upsert_entry(session, entry, raw)
                await session.commit()
            dates = sorted({entry.consumed_date for entry, _ in parsed if entry.consumed_date})
            backup = await self._push_unlocked(dates)
        details = f"Записано в базу: {len(parsed)}. Дней затронуто: {len(dates)}."
        status = "success" if backup.status == "success" else "error"
        await self._log("json_import", status, len(parsed), details if status == "success" else f"{details} {backup.details}")
        return MirrorResult("success", len(parsed), details, dates, backup.status, backup.details)

    async def push_dates(self, days: list[date], photos: bool = False) -> MirrorResult:
        """Обновляет зеркала указанных дней. Фото продуктов пересылает только когда менялись фото или названия."""
        async with self.lock:
            result = await self._push_unlocked(sorted(set(days)), photos=photos)
        if result.status == "error":
            await self._log("backup_push", "error", 0, result.details)
        return result

    async def push_all(self, sync_type: str = "manual_backup") -> MirrorResult:
        """Пересобирает все зеркала и отправляет их в резервные копии."""
        if dev_mode.get():
            return MirrorResult("error", 0, DEV_BACKUP_SKIPPED)
        async with self.lock:
            result = await self._push_all_unlocked(to_drive=True)
        await self._log(sync_type, result.status, result.items_processed, result.details)
        return result

    async def _push_all_unlocked(self, to_drive: bool) -> MirrorResult:
        """Собирает дни основной и резервной баз и пишет их заново."""
        try:
            async with SessionLocal() as session:
                days = await dates_with_data(session)
            async with BackupSessionLocal() as backup:
                days.update(await backup.scalars(select(DailyMirror.day)))
        except Exception as exc:
            return MirrorResult("error", 0, clip(f"Резервная база недоступна: {exc}"))
        return await self._push_unlocked(sorted(days), to_drive, photos=True)

    async def scheduled(self) -> None:
        """Плановый бэкап по расписанию. Сбой пишется в журнал, сервер продолжает работать."""
        try:
            await self.push_all("scheduled_backup")
        except Exception as exc:
            log_event("app", "error", "Плановый бэкап упал", str(exc)[:300], error_details(exc))

    async def restore_all(self) -> MirrorResult:
        """Восстанавливает основную базу из резервной."""
        if dev_mode.get():
            return MirrorResult("error", 0, DEV_BACKUP_SKIPPED)
        async with self.lock:
            result = await self._restore_unlocked()
        await self._log("disaster_restore", result.status, result.items_processed, result.details)
        return result

    async def restore_from_github(self) -> MirrorResult:
        """Восстанавливает данные с GitHub."""
        if dev_mode.get():
            return MirrorResult("error", 0, DEV_BACKUP_SKIPPED)
        if self.github is None or not self.github.enabled:
            return MirrorResult("error", 0, "GitHub-бэкап не настроен на сервере")
        async with self.lock:
            result = await self._restore_github_unlocked()
        await self._log("github_restore", result.status, result.items_processed, result.details)
        return result

    async def _restore_github_unlocked(self) -> MirrorResult:
        """Читает GitHub, записывает данные и пересобирает резервную базу."""
        try:
            files, documents = await self.github.fetch_all()
            days = [parse_mirror(day, payload) for day, payload in sorted(files.items())]
        except Exception as exc:
            return MirrorResult("error", 0, clip(f"Не удалось прочитать GitHub: {exc}"))
        if not days and not documents:
            return MirrorResult("error", 0, "На GitHub нет бэкапов — текущие данные не тронуты")
        result = await self._apply_restore(days, documents)
        if result.status == "success":
            backup = await self._push_all_unlocked(to_drive=False)
            if backup.status != "success":
                result.details += f" Резервная база не обновлена: {backup.details}"
        return result

    async def restore_from_drive(self) -> MirrorResult:
        """Восстанавливает данные с Google Drive."""
        if dev_mode.get():
            return MirrorResult("error", 0, DEV_BACKUP_SKIPPED)
        if self.drive is None or not self.drive.enabled:
            return MirrorResult("error", 0, "Google Drive не настроен на сервере")
        async with self.lock:
            result = await self._restore_drive_unlocked()
        await self._log("drive_restore", result.status, result.items_processed, result.details)
        return result

    async def _restore_drive_unlocked(self) -> MirrorResult:
        """Читает Drive, записывает данные и пересобирает резервную базу."""
        try:
            files, documents = await self.drive.fetch_all()
            days = [parse_mirror(day, payload) for day, payload in sorted(files.items())]
        except Exception as exc:
            return MirrorResult("error", 0, clip(f"Не удалось прочитать Google Drive: {exc}"))
        if not days and not documents:
            return MirrorResult("error", 0, "На Google Drive нет бэкапов — текущие данные не тронуты")
        result = await self._apply_restore(days, documents)
        if result.status == "success":
            # Drive is now the source of truth, so the backup DB is rebuilt from the restored data.
            backup = await self._push_all_unlocked(to_drive=False)
            if backup.status != "success":
                result.details += f" Резервная база не обновлена: {backup.details}"
        return result

    async def import_inbox(self) -> MirrorResult:
        """Импортирует заметки Gemini с Drive и убирает в корзину те, что удалось записать."""
        if dev_mode.get():
            return MirrorResult("error", 0, DEV_BACKUP_SKIPPED)
        if self.drive is None or not self.drive.enabled:
            return MirrorResult("error", 0, "Google Drive не настроен на сервере")
        self.inbox.checked_at = now_tz()
        try:
            notes = await self.drive.client.inbox()
        except Exception as exc:
            self.inbox.error = clip(f"Не удалось прочитать Drive: {exc}")[:300]
            return MirrorResult("error", 0, self.inbox.error)
        imported, files, failed, dates = 0, 0, [], set()
        for note in notes:
            payload = inbox_payload(note.text, require_marker=not note.in_folder)
            if payload is None:
                continue
            try:
                result = await self.import_text(payload)
            except ValueError as exc:
                failed.append(f"{note.name}: {exc}")
                if note.version not in self.inbox.reported:
                    self.inbox.reported.add(note.version)
                    log_event("app", "warning", f"Инбокс Drive: не разобрал «{note.name}»", clip(str(exc))[:300], {"Что делать": "Исправьте файл — он останется в папке до успешного импорта"})
                continue
            try:
                await self.drive.client.trash(note.id)
            except Exception as exc:
                log_event("app", "warning", f"Инбокс Drive: не удалил «{note.name}»", str(exc)[:300])
            imported += result.items_processed
            files += 1
            dates.update(result.dates)
        details = f"Файлов импортировано: {files}, записей: {imported}." + (f" С ошибкой: {len(failed)}." if failed else "")
        self.inbox.error = clip("; ".join(failed))[:300] if failed else ""
        self.inbox.imported_total += imported
        if files:
            log_event("app", "info", f"Инбокс Drive: записей — {imported}", details)
        return MirrorResult("error" if failed else "success", imported, details, sorted(dates))

    async def scheduled_inbox(self) -> None:
        """Проверка инбокса по расписанию."""
        try:
            await self.import_inbox()
        except Exception as exc:
            log_event("app", "error", "Проверка инбокса Drive упала", str(exc)[:300], error_details(exc))

    async def mirror_stats(self) -> tuple[int, datetime | None]:
        """Сколько дней лежит в резервной базе и когда её последний раз обновляли."""
        if dev_mode.get():
            return 0, None
        async with BackupSessionLocal() as backup:
            count = await backup.scalar(select(func.count()).select_from(DailyMirror))
            latest = await backup.scalar(select(func.max(DailyMirror.generated_at)))
        return int(count or 0), latest

    async def _push_unlocked(self, days: list[date], to_drive: bool = True, photos: bool = False) -> MirrorResult:
        """Пишет зеркала дней в резервную базу и ставит их в очередь Drive и GitHub."""
        if dev_mode.get():
            return MirrorResult("success", 0, DEV_BACKUP_SKIPPED, days, "success", DEV_BACKUP_SKIPPED)
        try:
            generated = now_tz()
            payloads, documents = await collect(days, generated, photos)
            if self.drive is not None and to_drive:
                self.drive.enqueue(payloads, documents)
            if self.github is not None and to_drive:
                self.github.enqueue(payloads, documents)
            async with BackupSessionLocal() as backup:
                for day, payload in payloads.items():
                    if payload is None:
                        await backup.execute(delete(DailyMirror).where(DailyMirror.day == day))
                        continue
                    statement = pg_insert(DailyMirror).values(
                        day=day,
                        month_cluster=month_cluster(day),
                        week_cluster=week_cluster(day),
                        payload=payload,
                        generated_at=generated,
                    )
                    await backup.execute(
                        statement.on_conflict_do_update(
                            index_elements=[DailyMirror.day],
                            set_={
                                "month_cluster": statement.excluded.month_cluster,
                                "week_cluster": statement.excluded.week_cluster,
                                "payload": statement.excluded.payload,
                                "generated_at": statement.excluded.generated_at,
                            },
                        )
                    )
                for key, payload in documents.items():
                    statement = pg_insert(BackupDocument).values(key=key, payload=payload, updated_at=generated)
                    await backup.execute(
                        statement.on_conflict_do_update(
                            index_elements=[BackupDocument.key],
                            set_={"payload": statement.excluded.payload, "updated_at": statement.excluded.updated_at},
                        )
                    )
                if "menu" in documents:
                    await backup.execute(delete(BackupDocument).where(BackupDocument.key == "presets"))
                await backup.commit()
        except Exception as exc:
            details = clip(f"Не удалось записать в резервную базу: {exc}")
            return MirrorResult("error", 0, details, days, "error", details)
        written = sum(1 for payload in payloads.values() if payload is not None)
        details = f"Зеркал дней обновлено: {written}."
        removed = len(payloads) - written
        if removed:
            details += f" Удалено пустых: {removed}."
        return MirrorResult("success", written, details, days, "success", details)

    async def _restore_unlocked(self) -> MirrorResult:
        """Читает резервную базу и заменяет ею основную."""
        try:
            async with BackupSessionLocal() as backup:
                mirrors = list(await backup.scalars(select(DailyMirror).order_by(DailyMirror.day)))
                documents = {row.key: row.payload for row in await backup.scalars(select(BackupDocument))}
            days = [parse_mirror(row.day, row.payload) for row in mirrors]
        except Exception as exc:
            return MirrorResult("error", 0, clip(f"Не удалось прочитать резервную базу: {exc}"))
        if not days and not documents:
            return MirrorResult("error", 0, "Резервная база пуста — текущие данные не тронуты")
        return await self._apply_restore(days, documents)

    async def export_full(self) -> dict:
        """Вся база одним документом: зеркало каждого дня, настройки, меню, продукты и фото."""
        generated = now_tz()
        async with self.lock:
            async with SessionLocal() as session:
                days = sorted(await dates_with_data(session))
            payloads, documents = await collect(days, generated, photos=True)
        return {
            "format": FULL_FORMAT,
            "version": FULL_VERSION,
            "generated_at": generated.isoformat(timespec="seconds"),
            "days": [payload for payload in payloads.values() if payload is not None],
            **documents,
        }

    async def restore_from_file(self, document) -> MirrorResult:
        """Заменяет журнал содержимым файла. Если файл битый, текущие данные не трогает."""
        if dev_mode.get():
            return MirrorResult("error", 0, DEV_BACKUP_SKIPPED)
        try:
            days, documents = parse_full_backup(document)
        except ValueError as exc:
            return MirrorResult("error", 0, clip(f"Файл не принят, данные не тронуты: {exc}"))
        if not days and not documents:
            return MirrorResult("error", 0, "Файл пустой — текущие данные не тронуты")
        async with self.lock:
            result = await self._apply_restore(days, documents)
            if result.status == "success":
                backup = await self._push_all_unlocked(to_drive=True)
                if backup.status != "success":
                    result.details += f" Бэкапы не обновлены: {backup.details}"
        await self._log("file_restore", result.status, result.items_processed, result.details)
        return result

    async def wipe_nutrition(self) -> MirrorResult:
        """Удаляет еду, воду, меню, чат и каталог. Вес и настройки остаются, бэкапы пересобираются."""
        if dev_mode.get():
            return MirrorResult("error", 0, DEV_BACKUP_SKIPPED)
        async with self.lock:
            try:
                async with SessionLocal() as session:
                    days = await dates_with_data(session)
                async with BackupSessionLocal() as backup:
                    days.update(await backup.scalars(select(DailyMirror.day)))
                if self.drive is not None and self.drive.enabled:
                    drive_days, _ = await self.drive.client.fetch_all()
                    days.update(drive_days)
                if self.github is not None and self.github.enabled:
                    github_days, _ = await self.github.client.fetch_all()
                    days.update(github_days)
            except Exception as exc:
                return MirrorResult("error", 0, clip(f"Ничего не удалено: не удалось собрать дни бэкапов: {exc}"))
            async with SessionLocal() as session:
                entries = await session.scalar(select(func.count()).select_from(NutritionEntry))
                for model in (NutritionEntry, WaterLog, Dish, ChatMessage, Product):
                    await session.execute(delete(model))
                await session.commit()
                forget_calorie_totals()
            result = await self._push_unlocked(sorted(days), photos=True)
        details = f"Удалено записей: {entries}. Бэкапы пересобраны по дням: {len(days)}. {result.details}"
        status = result.status
        await self._log("nutrition_wipe", status, int(entries or 0), details)
        return MirrorResult(status, int(entries or 0), details, sorted(days), result.backup_status, result.backup_details)

    async def _apply_restore(self, days: list[dict], documents: dict) -> MirrorResult:
        """Заменяет записи, воду и вес восстановленными днями и документами бэкапа."""
        entry_count = 0
        try:
            async with SessionLocal() as session:
                await session.execute(delete(NutritionEntry))
                forget_calorie_totals()
                await session.execute(delete(WaterLog))
                await session.execute(delete(WeightLog))
                now = now_tz()
                for day in days:
                    for entry, raw in day["entries"]:
                        await upsert_entry(session, entry, raw)
                        entry_count += 1
                    if day["water_extra_ml"] > 0:
                        session.add(WaterLog(day=day["date"], extra_ml=day["water_extra_ml"], updated_at=now))
                    if day["weight_kg"] is not None:
                        session.add(WeightLog(day=day["date"], weight_kg=day["weight_kg"], updated_at=now))
                menu = documents.get("menu")
                if not isinstance(menu, list):
                    menu = documents.get("presets")
                if isinstance(menu, list):
                    await session.execute(delete(Dish))
                    for item in menu:
                        dish = DishCreate.model_validate(item)
                        session.add(Dish(**dish.model_dump(), created_at=now))
                await apply_settings(session, documents.get("settings"), days)
                await catalog.apply_document(session, documents.get("products"))
                await session.flush()
                await sync_current_weight(session)
                await catalog.apply_photos(session, documents.get("photos"))
                await session.commit()
        except Exception as exc:
            return MirrorResult("error", 0, clip(f"Не удалось записать восстановленные данные: {exc}"))
        catalog.changed.set()
        details = f"Восстановлено записей: {entry_count}, дней: {len(days)}."
        return MirrorResult("success", entry_count, details, [day["date"] for day in days])


async def collect(days: list[date], generated: datetime, photos: bool) -> tuple[dict[date, dict | None], dict]:
    """Зеркала дней и общие документы в том виде, в каком они уходят в бэкап. Пустой день помечается на удаление."""
    async with SessionLocal() as session:
        settings = await ensure_settings(session)
        payloads: dict[date, dict | None] = {}
        for day in days:
            rows = await entries_for_date(session, day)
            water = await water_extra(session, day)
            weight = await weight_on(session, day)
            if not rows and not water and weight is None:
                payloads[day] = None
                continue
            payloads[day] = build_daily_backup(day, rows, settings, generated, water, weight)
        documents = {
            "settings": settings_document(settings),
            "menu": [dish_document(dish) for dish in await all_dishes(session)],
            "products": catalog.products_document(list(await session.scalars(select(Product)))),
        }
        if photos:
            documents["photos"] = await catalog.photos_document(session)
    return payloads, documents


def parse_full_backup(document) -> tuple[list[dict], dict]:
    """Дни и документы из файла полной копии. Если это не такой файл, бросает ошибку."""
    if not isinstance(document, dict) or document.get("format") != FULL_FORMAT:
        raise ValueError(f"Это не файл полной копии AnemoBook (нужно поле format = «{FULL_FORMAT}»)")
    raw_days = document.get("days")
    if not isinstance(raw_days, list):
        raise ValueError("В файле нет массива days")
    days = []
    for payload in raw_days:
        try:
            day = date.fromisoformat(str((payload or {}).get("date")))
        except (AttributeError, ValueError) as exc:
            raise ValueError("У дня в файле нет корректной даты (date)") from exc
        days.append(parse_mirror(day, payload))
    days.sort(key=lambda item: item["date"])
    documents = {key: document[key] for key in FULL_DOCUMENTS if key in document}
    if "menu" not in documents and isinstance(document.get("presets"), list):
        documents["menu"] = document["presets"]
    return days, documents


def parse_mirror(day: date, payload: dict) -> dict:
    """Разбирает зеркало одного дня: записи, ручная вода, вес и нормы на тот день."""
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
        raise ValueError(f"{day.isoformat()}: нет массива entries")
    entries = []
    for raw in payload["entries"]:
        if not isinstance(raw, dict):
            raise ValueError(f"{day.isoformat()}: запись должна быть объектом")
        entries.append((EntryIn.model_validate(raw), raw))
    weight = payload.get("weight_kg")
    return {
        "date": day,
        "entries": entries,
        "water_extra_ml": int(payload.get("water_extra_ml") or 0),
        "weight_kg": float(weight) if weight is not None else None,
        "targets": payload.get("targets") if isinstance(payload.get("targets"), dict) else {},
    }


def newest_targets(days: list[dict]) -> dict:
    """Нормы из самого свежего дня, если отдельного файла настроек в бэкапе нет."""
    for day in reversed(days):
        if day["targets"]:
            return day["targets"]
    return {}


async def apply_settings(session, document: dict | None, days: list[dict]) -> None:
    """Возвращает нормы и вес из бэкапа. Потом текущий вес всё равно берётся из последнего замера."""
    source = document if isinstance(document, dict) else newest_targets(days)
    if not source:
        return
    row = await session.get(UserSettings, 1)
    if row is None:
        row = default_settings()
        session.add(row)
    for key in TARGET_KEYS:
        if key in source and source[key] is not None:
            setattr(row, key, int(source[key]))
    if source.get("current_weight_kg") is not None:
        row.current_weight_kg = float(source["current_weight_kg"])
    row.updated_at = now_tz()
