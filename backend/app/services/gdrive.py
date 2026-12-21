import asyncio
import json
import logging
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import httpx

from app.core.config import get_settings
from app.core.timeutil import month_cluster, now_tz, week_cluster
from app.services.applog import log_event

logger = logging.getLogger(__name__)

API = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER = "application/vnd.google-apps.folder"
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
DOWNLOAD_CONCURRENCY = 8
DOCUMENT_FILES = {"_settings.json": "settings", "_presets.json": "presets", "_products.json": "products", "_photos.json": "photos"}
GOOGLE_DOC = "application/vnd.google-apps.document"
INBOX_FOLDER = "AnemoBook Inbox"
INBOX_MARKER = "ANEMOBOOK_IMPORT"
INBOX_MAX_BYTES = 1_000_000
INBOX_LIMIT = 50


class DriveError(RuntimeError):
    pass


@dataclass
class InboxFile:
    id: str
    name: str
    version: str
    text: str
    in_folder: bool


def inbox_payload(text: str, require_marker: bool) -> str | None:
    """The JSON part of an inbox note; docs found by search must carry the marker on a line of its own."""
    lines = text.lstrip("\ufeff").splitlines()
    for index, line in enumerate(lines):
        if line.strip(" \t*#`_>").upper() == INBOX_MARKER:
            return "\n".join(lines[index + 1 :])
    return None if require_marker else text


def day_path(day: date) -> tuple[str, str, str]:
    """Month folder (by the week's start), week folder, file name — as in the original backup layout."""
    return month_cluster(day), week_cluster(day), f"{day.isoformat()}.json"


def day_from_name(name: str) -> date | None:
    if not name.endswith(".json"):
        return None
    try:
        return date.fromisoformat(name[:-5])
    except ValueError:
        return None


class DriveClient:
    def __init__(self, token_path: str, root_id: str) -> None:
        self.token_path = token_path
        self.root_id = root_id
        self._access = ""
        self._expires_at = 0.0
        self._folders: dict[tuple[str, str], str] = {}

    async def _token(self, client: httpx.AsyncClient) -> str:
        if self._access and time.time() < self._expires_at - 60:
            return self._access
        try:
            stored = json.loads(Path(self.token_path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise DriveError(f"Нет токена Google ({self.token_path})") from exc
        response = await client.post(
            stored.get("token_uri", "https://oauth2.googleapis.com/token"),
            data={
                "client_id": stored["client_id"],
                "client_secret": stored["client_secret"],
                "refresh_token": stored["refresh_token"],
                "grant_type": "refresh_token",
            },
        )
        if response.status_code != 200:
            reason = response.json().get("error", response.status_code) if response.content else response.status_code
            hint = " — токен отозван или истёк, нужна повторная авторизация" if reason == "invalid_grant" else ""
            raise DriveError(f"Google не обновил токен: {reason}{hint}")
        body = response.json()
        self._access = body["access_token"]
        self._expires_at = time.time() + int(body.get("expires_in", 3600))
        return self._access

    async def _call(self, client: httpx.AsyncClient, method: str, url: str, **kwargs) -> httpx.Response:
        for attempt in range(2):
            headers = {**kwargs.pop("headers", {}), "Authorization": f"Bearer {await self._token(client)}"}
            response = await client.request(method, url, headers=headers, **kwargs)
            if response.status_code == 401 and attempt == 0:
                self._access = ""
                continue
            if response.status_code >= 400 and not (method == "DELETE" and response.status_code == 404):
                raise DriveError(f"Drive {method} {response.status_code}: {response.text[:200]}")
            return response
        raise DriveError("Drive отклонил токен")

    async def ping(self, timeout: httpx.Timeout) -> str:
        """Reads the backups folder's name: proves the network path, the token and access to the folder."""
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await self._call(client, "GET", f"{API}/{self.root_id}", params={"fields": "name"})
        return str(response.json().get("name") or "")

    async def _find(self, client: httpx.AsyncClient, parent: str, name: str, folder: bool) -> str | None:
        kind = f"mimeType = '{FOLDER}'" if folder else f"mimeType != '{FOLDER}'"
        query = f"'{parent}' in parents and name = '{name}' and {kind} and trashed = false"
        response = await self._call(client, "GET", API, params={"q": query, "fields": "files(id)", "pageSize": 1})
        files = response.json().get("files", [])
        return files[0]["id"] if files else None

    async def _folder(self, client: httpx.AsyncClient, parent: str, name: str) -> str:
        key = (parent, name)
        if key not in self._folders:
            found = await self._find(client, parent, name, folder=True)
            if found is None:
                created = await self._call(client, "POST", API, params={"fields": "id"}, json={"name": name, "mimeType": FOLDER, "parents": [parent]})
                found = created.json()["id"]
            self._folders[key] = found
        return self._folders[key]

    async def _put_json(self, client: httpx.AsyncClient, parent: str, name: str, payload) -> None:
        content = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        existing = await self._find(client, parent, name, folder=False)
        if existing:
            await self._call(client, "PATCH", f"{UPLOAD}/{existing}", params={"uploadType": "media"}, content=content, headers={"Content-Type": "application/json"})
            return
        boundary = "nutrition-backup-boundary"
        meta = json.dumps({"name": name, "parents": [parent], "mimeType": "application/json"})
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
            f"--{boundary}\r\nContent-Type: application/json\r\n\r\n"
        ).encode("utf-8") + content + f"\r\n--{boundary}--".encode("utf-8")
        await self._call(
            client, "POST", UPLOAD, params={"uploadType": "multipart", "fields": "id"}, content=body, headers={"Content-Type": f"multipart/related; boundary={boundary}"}
        )

    async def _delete(self, client: httpx.AsyncClient, parent: str, name: str) -> None:
        existing = await self._find(client, parent, name, folder=False)
        if existing:
            await self._call(client, "DELETE", f"{API}/{existing}")

    async def _list(self, client: httpx.AsyncClient, parent: str) -> list[dict]:
        files: list[dict] = []
        page = None
        while True:
            params = {"q": f"'{parent}' in parents and trashed = false", "fields": "nextPageToken, files(id, name, mimeType)", "pageSize": 1000}
            if page:
                params["pageToken"] = page
            body = (await self._call(client, "GET", API, params=params)).json()
            files.extend(body.get("files", []))
            page = body.get("nextPageToken")
            if not page:
                return files

    async def fetch_all(self) -> tuple[dict[date, dict], dict]:
        """Reads every day file and the shared documents back from the month/week tree."""
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            day_ids: dict[date, str] = {}
            document_ids: dict[str, str] = {}
            for item in await self._list(client, self.root_id):
                if item["mimeType"] != FOLDER:
                    if item["name"] in DOCUMENT_FILES:
                        document_ids[DOCUMENT_FILES[item["name"]]] = item["id"]
                    continue
                for week in await self._list(client, item["id"]):
                    if week["mimeType"] != FOLDER:
                        continue
                    for file in await self._list(client, week["id"]):
                        day = day_from_name(file["name"])
                        if day is not None:
                            day_ids[day] = file["id"]
            gate = asyncio.Semaphore(DOWNLOAD_CONCURRENCY)

            async def download(file_id: str):
                async with gate:
                    response = await self._call(client, "GET", f"{API}/{file_id}", params={"alt": "media"})
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise DriveError(f"Файл {file_id} на Drive — не JSON") from exc

            day_payloads = await asyncio.gather(*(download(file_id) for file_id in day_ids.values()))
            documents = {key: await download(file_id) for key, file_id in document_ids.items()}
        return dict(zip(day_ids, day_payloads)), documents

    async def inbox(self) -> list[InboxFile]:
        """Notes waiting for import: anything in the «AnemoBook Inbox» folder plus Google Docs anywhere that carry the marker."""
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            folder = await self._folder(client, "root", INBOX_FOLDER)
            queries = (
                (True, f"'{folder}' in parents and trashed = false and mimeType != '{FOLDER}'"),
                (False, f"mimeType = '{GOOGLE_DOC}' and fullText contains '{INBOX_MARKER}' and trashed = false"),
            )
            found: dict[str, tuple[dict, bool]] = {}
            for in_folder, query in queries:
                # Drive refuses orderBy together with fullText, so the order is restored below.
                params = {"q": query, "fields": "files(id, name, mimeType, modifiedTime, size)", "pageSize": INBOX_LIMIT}
                for item in (await self._call(client, "GET", API, params=params)).json().get("files", []):
                    found.setdefault(item["id"], (item, in_folder))
            notes: list[InboxFile] = []
            for item, in_folder in sorted(found.values(), key=lambda pair: pair[0].get("modifiedTime", "")):
                mime_type = item.get("mimeType", "")
                readable = mime_type == GOOGLE_DOC or mime_type.startswith("text/") or mime_type == "application/json"
                if not readable or int(item.get("size") or 0) > INBOX_MAX_BYTES:
                    continue
                if mime_type == GOOGLE_DOC:
                    response = await self._call(client, "GET", f"{API}/{item['id']}/export", params={"mimeType": "text/plain"})
                else:
                    response = await self._call(client, "GET", f"{API}/{item['id']}", params={"alt": "media"})
                text = response.content[:INBOX_MAX_BYTES].decode("utf-8-sig", errors="replace")
                notes.append(InboxFile(item["id"], item.get("name", ""), f"{item['id']}@{item.get('modifiedTime', '')}", text, in_folder))
            return notes

    async def trash(self, file_id: str) -> None:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            await self._call(client, "PATCH", f"{API}/{file_id}", params={"fields": "id"}, json={"trashed": True})

    async def sync(self, days: dict[date, dict | None], documents: dict) -> int:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            written = 0
            for day, payload in sorted(days.items()):
                month, week, name = day_path(day)
                week_id = await self._folder(client, await self._folder(client, self.root_id, month), week)
                if payload is None:
                    await self._delete(client, week_id, name)
                else:
                    await self._put_json(client, week_id, name, payload)
                    written += 1
            for key, payload in documents.items():
                await self._put_json(client, self.root_id, f"_{key}.json", payload)
            return written


@dataclass
class DriveStatus:
    enabled: bool
    last_success_at: datetime | None = None
    last_error: str = ""
    last_error_at: datetime | None = None
    pending_days: int = 0


class DriveBackup:
    """Uploads mirrors in the background so slow Drive calls never delay API responses."""

    def __init__(self) -> None:
        settings = get_settings()
        self.enabled = bool(settings.gdrive_backups_folder_id) and Path(settings.google_token_path).is_file()
        self.client = DriveClient(settings.google_token_path, settings.gdrive_backups_folder_id) if self.enabled else None
        self.status = DriveStatus(self.enabled)
        self._days: dict[date, dict | None] = {}
        self._documents: dict = {}
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self.enabled and self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None

    async def fetch_all(self) -> tuple[dict[date, dict], dict]:
        if not self.enabled:
            raise DriveError("Google Drive не настроен на сервере")
        return await self.client.fetch_all()

    def enqueue(self, days: dict[date, dict | None], documents: dict) -> None:
        if not self.enabled:
            return
        self._days.update(days)
        self._documents.update(documents)
        self.status.pending_days = len(self._days)
        self._wake.set()

    async def _run(self) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            days, documents = self._days, self._documents
            self._days, self._documents = {}, {}
            started = time.perf_counter()
            try:
                written = await self.client.sync(days, documents)
            except Exception as exc:
                if not self.status.last_error:
                    log_event("app", "warning", "Google Drive: выгрузка не удалась", str(exc)[:300], {"Дней в очереди": len(days), "Повтор": "раз в минуту"})
                for day, payload in days.items():
                    self._days.setdefault(day, payload)
                for key, payload in documents.items():
                    self._documents.setdefault(key, payload)
                self.status.last_error = str(exc)[:300]
                self.status.last_error_at = now_tz()
                self.status.pending_days = len(self._days)
                await asyncio.sleep(60)
                self._wake.set()
                continue
            elapsed = (time.perf_counter() - started) * 1000
            if self.status.last_error:
                log_event("app", "info", "Google Drive: связь восстановлена", "Очередь выгружена после ошибки", duration_ms=elapsed)
            removed = len(days) - written
            log_event(
                "app",
                "info",
                f"Google Drive: выгружено дней — {written}",
                ", ".join(day.isoformat() for day in sorted(days)[:10]) + (" …" if len(days) > 10 else ""),
                {"Удалено пустых": removed} if removed else {},
                elapsed,
            )
            self.status.last_success_at = now_tz()
            self.status.last_error = ""
            self.status.pending_days = len(self._days)
