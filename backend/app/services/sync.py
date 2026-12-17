import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.timeutil import now_tz
from app.db.models import NutritionEntry, UserSettings
from app.db.session import SessionLocal
from app.schemas.nutrition import InboxEntry
from app.services.gemini_parser import inbox_document
from app.services.inbox_paste import parse_inbox_text
from app.services.backup import backup_location, build_daily_backup, dump_backup
from app.services.media_images import ensure_product_image, existing_media_path, has_raster_image, media_mime, product_slug
from app.services.drive_client import DriveClient, DriveNotConfigured, load_credentials, token_path_for
from app.services.repository import (
    add_log,
    entries_for_date,
    ensure_settings,
    missing_photo_ids,
    save_photo,
    set_photo_for_item,
    upsert_entry,
)

logger = logging.getLogger(__name__)

TARGET_KEYS = ("daily_calorie_target", "maintenance_calories", "daily_water_target_ml")


@dataclass
class SyncResult:
    status: str
    items_processed: int
    details: str
    drive_status: str = "success"
    drive_details: str = ""


def clip(text: str) -> str:
    compact = " ".join(str(text).split())
    return compact[:2000]


class DriveSyncService:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.lock = asyncio.Lock()

    def configured(self) -> bool:
        path = Path(self.settings.google_credentials_path)
        return bool(
            self.settings.gdrive_inbox_folder_id
            and self.settings.gdrive_backups_folder_id
            and (path.is_file() or token_path_for(path).is_file())
        )

    def _client(self) -> DriveClient:
        if not self.settings.gdrive_inbox_folder_id or not self.settings.gdrive_backups_folder_id:
            raise DriveNotConfigured("В .env не заданы ID папок Google Диска")
        return DriveClient(load_credentials(Path(self.settings.google_credentials_path)))

    async def _log(self, sync_type: str, status: str, items_processed: int, details: str) -> None:
        async with SessionLocal() as session:
            await add_log(session, sync_type, status, items_processed, clip(details))

    async def sync_inbox(self, sync_type: str, push_today: bool) -> SyncResult:
        async with self.lock:
            return await self._sync_inbox_unlocked(sync_type, push_today)

    async def scheduled(self) -> None:
        if not self.configured():
            logger.info("scheduled sync skipped: Google Drive is not configured")
            return
        try:
            await self.sync_inbox("scheduled_inbox", push_today=False)
        except Exception:
            logger.exception("scheduled inbox sync failed")

    async def import_text(self, text: str) -> SyncResult:
        entries = parse_inbox_text(text)
        async with self.lock:
            async with SessionLocal() as session:
                for entry in entries:
                    await upsert_entry(session, entry, entry.model_dump(mode="json"))
                await session.commit()
            dates = sorted({entry.consumed_date for entry in entries if entry.consumed_date is not None})
            drawn, draw_problems = await self._draw_missing_images()
            photo_note = ""
            photo_problems: list[str] = []
            if any(entry.photo_file_id for entry in entries):
                try:
                    saved, photo_problems = await self._cache_missing_photos(self._client())
                    if saved:
                        photo_note = f" Новых фото: {saved}."
                except Exception as exc:
                    photo_problems.append(str(exc))
            backup = await self._push_dates_unlocked(dates)
            details = f"Записано: {len(entries)}."
            if drawn:
                details += f" Сгенерировано фото: {drawn}."
            details += photo_note
            problems = photo_problems + draw_problems
            if problems:
                details += " Ошибки: " + "; ".join(problems)
            if backup.status == "error":
                details = clip(f"{details} {backup.details}")
                await self._log("manual_import", "error", len(entries), details)
                return SyncResult("error", len(entries), details)
            status = "error" if problems else "success"
            details = clip(details)
            await self._log("manual_import", status, len(entries), details)
            return SyncResult(status, len(entries), details)

    async def save_confirmed(self, entries: list[InboxEntry]) -> SyncResult:
        if not entries:
            raise ValueError("Нет записей для сохранения")
        if len(entries) > 30:
            raise ValueError("За один раз можно сохранить не больше 30 позиций")
        ids = [entry.id for entry in entries]
        if len(ids) != len(set(ids)):
            raise ValueError("В списке повторяются id")
        async with self.lock:
            async with SessionLocal() as session:
                for entry in entries:
                    await upsert_entry(session, entry, inbox_document(entry))
                await session.commit()
            drawn, draw_problems = await self._draw_missing_images()
            uploaded, drive_errors = await self._upload_inbox_files(entries)
            dates = sorted({entry.consumed_date for entry in entries if entry.consumed_date is not None})
            backup = await self._push_dates_unlocked(dates)
            if backup.status == "error":
                drive_errors.append(backup.details)
            details = f"Записано: {len(entries)}."
            if drawn:
                details += f" Сгенерировано фото: {drawn}."
            if draw_problems:
                details += " Ошибки: " + "; ".join(draw_problems)
            drive_status = "error" if drive_errors or uploaded != len(entries) else "success"
            drive_details = f"На Диск выгружено файлов: {uploaded}."
            if drive_errors:
                drive_details += " Ошибки: " + "; ".join(drive_errors)
            await self._log(
                "quick_entry",
                "error" if drive_status == "error" or draw_problems else "success",
                len(entries),
                clip(f"{details} {drive_details}"),
            )
            return SyncResult("success", len(entries), clip(details), drive_status, clip(drive_details))

    async def _upload_inbox_files(self, entries: list[InboxEntry]) -> tuple[int, list[str]]:
        try:
            client = self._client()
        except Exception as exc:
            return 0, [str(exc)]
        folder_id = self.settings.gdrive_inbox_folder_id
        uploaded = 0
        errors: list[str] = []
        for entry in entries:
            payload = json.dumps(inbox_document(entry), ensure_ascii=False, indent=2)
            try:
                await asyncio.to_thread(client.upsert_text, folder_id, f"{entry.id}.json", payload)
                uploaded += 1
            except Exception as exc:
                errors.append(f"{entry.id}: {exc}")
        return uploaded, errors

    async def push_dates(self, days: list[date]) -> SyncResult:
        unique = sorted(set(days))
        if not unique:
            return SyncResult("success", 0, "Нет дат для бэкапа")
        async with self.lock:
            return await self._push_dates_unlocked(unique)

    async def restore_all(self) -> SyncResult:
        async with self.lock:
            return await self._restore_unlocked()

    async def _sync_inbox_unlocked(self, sync_type: str, push_today: bool) -> SyncResult:
        try:
            client = self._client()
            files = await asyncio.to_thread(client.list_json_files, self.settings.gdrive_inbox_folder_id)
        except Exception as exc:
            details = clip(f"Не удалось прочитать Inbox: {exc}")
            await self._log(sync_type, "error", 0, details)
            return SyncResult("error", 0, details)

        processed = 0
        errors: list[str] = []
        affected: set[date] = set()
        for file in files:
            try:
                text = await asyncio.to_thread(client.download_text, file["id"])
                raw = json.loads(text)
                if not isinstance(raw, dict):
                    raise ValueError("JSON должен быть объектом")
                entry = InboxEntry.model_validate(raw)
                async with SessionLocal() as session:
                    await upsert_entry(session, entry, raw)
                    await session.commit()
                affected.add(entry.consumed_date)
                processed += 1
                try:
                    await asyncio.to_thread(client.delete_file, file["id"])
                except Exception as exc:
                    errors.append(f"{file['name']}: записано в БД, но не удалено из Inbox ({exc})")
            except Exception as exc:
                errors.append(f"{file['name']}: {exc}")

        if push_today:
            affected.add(now_tz().date())

        saved_photos, photo_problems = await self._cache_missing_photos(client)
        if photo_problems:
            errors.append("Фото: " + "; ".join(photo_problems))
        drawn, draw_problems = await self._draw_missing_images()
        if draw_problems:
            errors.append("Картинки: " + "; ".join(draw_problems))

        backup = await self._push_dates_with_client(client, sorted(affected))
        inbox_status = "error" if errors else "success"
        details = f"Файлов обработано: {processed}."
        if saved_photos:
            details += f" Новых фото: {saved_photos}."
        if drawn:
            details += f" Сгенерировано фото: {drawn}."
        if errors:
            details += " Ошибки: " + "; ".join(errors)
        await self._log(sync_type, inbox_status, processed, details)
        if backup.status == "error":
            return SyncResult("error", processed, clip(f"{details} {backup.details}"))
        if errors:
            return SyncResult("error", processed, clip(details))
        return SyncResult("success", processed, clip(details))

    async def _cache_missing_photos(self, client: DriveClient) -> tuple[int, list[str]]:
        async with SessionLocal() as session:
            missing = await missing_photo_ids(session)
        saved = 0
        problems: list[str] = []
        for file_id in missing:
            try:
                content, mime = await asyncio.to_thread(client.download_image, file_id)
            except Exception as exc:
                problems.append(f"{file_id}: {exc}")
                continue
            async with SessionLocal() as session:
                if await save_photo(session, file_id, mime, content):
                    saved += 1
                await session.commit()
        return saved, problems

    async def _draw_missing_images(self) -> tuple[int, list[str]]:
        async with SessionLocal() as session:
            rows = await session.execute(select(NutritionEntry.item_name, NutritionEntry.photo_file_id))
        names = sorted({name for name, photo_id in rows if name and not photo_id})
        created = 0
        problems: list[str] = []
        client: DriveClient | None = None
        photos_folder = self.settings.gdrive_photos_folder_id.strip()
        if photos_folder:
            try:
                client = self._client()
            except Exception as exc:
                problems.append(f"Диск для фото: {exc}")
        for name in names:
            try:
                made = await asyncio.to_thread(ensure_product_image, name, None, allow_ai=True)
                path = existing_media_path(name)
                if not path or not has_raster_image(name):
                    await asyncio.to_thread(ensure_product_image, name, None, allow_ai=False)
                    continue
                if made:
                    created += 1
                if client and photos_folder:
                    content = path.read_bytes()
                    mime = media_mime(path)
                    file_name = f"{product_slug(name)}{path.suffix.lower()}"
                    file_id = await asyncio.to_thread(client.upsert_bytes, photos_folder, file_name, content, mime)
                    async with SessionLocal() as session:
                        await save_photo(session, file_id, mime, content)
                        await set_photo_for_item(session, name, file_id)
                        await session.commit()
            except Exception as exc:
                try:
                    await asyncio.to_thread(ensure_product_image, name, None, allow_ai=False)
                except Exception:
                    pass
                problems.append(f"{name}: {exc}")
                text = str(exc).casefold()
                if "квота" in text or "resource_exhausted" in text or "429" in text:
                    remaining = len(names) - names.index(name) - 1
                    if remaining:
                        problems.append(f"Остальные {remaining} без фото пропущены из-за лимита Gemini")
                    break
        return created, problems

    async def _push_dates_unlocked(self, days: list[date]) -> SyncResult:
        try:
            client = self._client()
        except Exception as exc:
            details = clip(str(exc))
            await self._log("backup_push", "error", 0, details)
            return SyncResult("error", 0, details)
        return await self._push_dates_with_client(client, days)

    async def _push_dates_with_client(self, client: DriveClient, days: list[date]) -> SyncResult:
        if not days:
            return SyncResult("success", 0, "Бэкап не требовался")
        errors: list[str] = []
        for day in days:
            try:
                await self._push_day(client, day)
            except Exception as exc:
                errors.append(f"{day.isoformat()}: {exc}")
        status = "error" if errors else "success"
        details = f"Дней выгружено: {len(days) - len(errors)}."
        if errors:
            details += " Ошибки: " + "; ".join(errors)
        await self._log("backup_push", status, len(days), details)
        return SyncResult(status, len(days) - len(errors), clip(details))

    async def _push_day(self, client: DriveClient, day: date) -> None:
        async with SessionLocal() as session:
            settings = await ensure_settings(session)
            rows = await entries_for_date(session, day)
            payload = build_daily_backup(day, rows, settings, now_tz())
        text = dump_backup(payload)

        def upload() -> None:
            month_name, week_name, file_name = backup_location(day)
            month_id = client.ensure_folder(self.settings.gdrive_backups_folder_id, month_name)
            week_id = client.ensure_folder(month_id, week_name)
            client.upsert_text(week_id, file_name, text)

        await asyncio.to_thread(upload)

    async def _restore_unlocked(self) -> SyncResult:
        try:
            client = self._client()
            raw_files = await asyncio.to_thread(client.collect_backup_payloads, self.settings.gdrive_backups_folder_id)
            days = [_parse_backup(name, payload) for name, payload in raw_files]
            days.sort(key=lambda item: (item["date"], item["name"]))
        except Exception as exc:
            details = clip(f"Не удалось прочитать Backups: {exc}")
            await self._log("disaster_restore", "error", 0, details)
            return SyncResult("error", 0, details)

        targets = _newest_targets(days)
        entry_count = 0
        try:
            async with SessionLocal() as session:
                await session.execute(delete(NutritionEntry))
                for day in days:
                    for model, raw in day["entries"]:
                        await upsert_entry(session, model, raw)
                        entry_count += 1
                if targets is not None:
                    await _apply_targets(session, targets)
                await session.commit()
        except Exception as exc:
            details = clip(f"Не удалось записать восстановленные данные: {exc}")
            await self._log("disaster_restore", "error", 0, details)
            return SyncResult("error", 0, details)

        await self._log("disaster_restore", "success", entry_count, f"Восстановлено записей: {entry_count}")
        inbox = await self._sync_inbox_unlocked("manual_inbox", push_today=False)
        if inbox.status == "error":
            return SyncResult("error", entry_count, clip(f"Бэкапы восстановлены ({entry_count}). Inbox: {inbox.details}"))
        return SyncResult("success", entry_count + inbox.items_processed, clip(f"Бэкапы: {entry_count}. Inbox: {inbox.details}"))


def _parse_backup(name: str, payload: dict) -> dict:
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
        raise ValueError(f"{name}: нет массива entries")
    raw_date = payload.get("date") or name.removesuffix(".json")
    parsed_date = date.fromisoformat(str(raw_date))
    entries = []
    for raw in payload["entries"]:
        if not isinstance(raw, dict):
            raise ValueError(f"{name}: запись должна быть объектом")
        entries.append((InboxEntry.model_validate(raw), raw))
    targets = payload.get("targets") if isinstance(payload.get("targets"), dict) else {}
    return {"date": parsed_date, "name": name, "entries": entries, "targets": targets}


def _newest_targets(days: list[dict]) -> dict | None:
    for day in reversed(days):
        targets = day["targets"]
        if all(key in targets for key in TARGET_KEYS):
            return {key: int(targets[key]) for key in TARGET_KEYS}
    return None


async def _apply_targets(session, targets: dict) -> None:
    row = await session.get(UserSettings, 1)
    if row is None:
        row = UserSettings(
            id=1,
            daily_calorie_target=targets["daily_calorie_target"],
            maintenance_calories=targets["maintenance_calories"],
            daily_water_target_ml=targets["daily_water_target_ml"],
            current_weight_kg=95.0,
            updated_at=now_tz(),
        )
        session.add(row)
        return
    row.daily_calorie_target = targets["daily_calorie_target"]
    row.maintenance_calories = targets["maintenance_calories"]
    row.daily_water_target_ml = targets["daily_water_target_ml"]
    row.updated_at = now_tz()
