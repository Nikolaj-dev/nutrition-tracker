"""Копия дней в закрытом репозитории GitHub: те же зеркала, что уходят на Drive."""

import asyncio
import base64
import contextlib
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import httpx

from app.core.config import get_settings
from app.core.timeutil import now_tz
from app.services.applog import log_event
from app.services.gdrive import day_from_name

API = "https://api.github.com"
TIMEOUT = httpx.Timeout(40.0, connect=12.0)
DEBOUNCE = 25
DOCUMENT_FILES = {"_settings.json": "settings", "_menu.json": "menu", "_presets.json": "presets", "_products.json": "products"}
PHOTO_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
EXT_MIME = {ext: mime for mime, ext in PHOTO_EXT.items()}
README = (
    "Закрытая копия данных AnemoBook.\n\n"
    "days/ — зеркало каждого дня (записи, вода, вес).\n"
    "_settings.json, _menu.json, _products.json — цели, меню и каталог. Старые копии с _presets.json тоже читаются.\n"
    "photos/ — свои фото продуктов.\n\n"
    "Репозиторий должен оставаться закрытым: здесь личные записи о питании.\n"
)


class GithubError(RuntimeError):
    """Ошибка GitHub-бэкапа: нет токена, репозиторий открыт или отказ API."""


def photo_name(name: str, mime_type: str) -> str:
    """Имя файла фото в репозитории. Считается от названия продукта, чтобы одно фото не плодилось."""
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]
    return f"photos/{digest}.{PHOTO_EXT.get(mime_type, 'bin')}"


class GithubClient:
    """Пишет бэкап коммитами в ветку main и читает его обратно."""

    def __init__(self, token_path: str, repo: str) -> None:
        """Запоминает путь к токену и имя репозитория."""
        self.token_path = token_path
        self.repo = repo.strip().strip("/")

    def token(self) -> str:
        """Читает токен с диска. Пустой или отсутствующий файл — ошибка бэкапа."""
        try:
            value = Path(self.token_path).read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise GithubError(f"Нет токена GitHub ({self.token_path})") from exc
        if not value:
            raise GithubError(f"Пустой токен GitHub ({self.token_path})")
        return value

    def headers(self) -> dict[str, str]:
        """Заголовки запросов к GitHub API."""
        return {
            "Authorization": f"Bearer {self.token()}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "AnemoBook",
        }

    async def call(self, client: httpx.AsyncClient, method: str, path: str, **kwargs) -> httpx.Response:
        """Делает запрос к GitHub и превращает отказ в понятную ошибку."""
        response = await client.request(method, API + path, headers=self.headers(), **kwargs)
        if response.status_code >= 400:
            raise GithubError(f"GitHub {method} {response.status_code}: {response.text[:200]}")
        return response

    async def repo_info(self, client: httpx.AsyncClient) -> dict:
        """Читает репозиторий и останавливает выгрузку, если он вдруг стал открытым."""
        info = (await self.call(client, "GET", f"/repos/{self.repo}")).json()
        if not info.get("private"):
            raise GithubError("репозиторий бэкапов открытый — выгрузка остановлена, сделайте его Private")
        return info

    async def ping(self, timeout: httpx.Timeout) -> str:
        """Проверяет доступ к закрытому репозиторию для экрана состояния."""
        async with httpx.AsyncClient(timeout=timeout) as client:
            info = await self.repo_info(client)
        return f"{info.get('full_name', self.repo)}, закрытый"

    async def head(self, client: httpx.AsyncClient) -> tuple[str | None, str | None]:
        """Текущий коммит и дерево ветки main. Пустой репозиторий ещё без ветки."""
        response = await client.get(f"{API}/repos/{self.repo}/git/ref/heads/main", headers=self.headers())
        # An empty repo answers 409, a missing branch answers 404.
        if response.status_code in (404, 409):
            return None, None
        if response.status_code >= 400:
            raise GithubError(f"GitHub GET ref {response.status_code}: {response.text[:200]}")
        commit = response.json()["object"]["sha"]
        tree = (await self.call(client, "GET", f"/repos/{self.repo}/git/commits/{commit}")).json()["tree"]["sha"]
        return commit, tree

    async def tree_paths(self, client: httpx.AsyncClient, tree: str) -> set[str]:
        """Список файлов в дереве коммита, чтобы понять, что удалить или оставить."""
        body = (await self.call(client, "GET", f"/repos/{self.repo}/git/trees/{tree}", params={"recursive": "1"})).json()
        return {item["path"] for item in body.get("tree", []) if item.get("type") == "blob"}

    async def blob(self, client: httpx.AsyncClient, content: bytes) -> str:
        """Кладёт содержимое файла в GitHub и возвращает его sha."""
        payload = {"content": base64.b64encode(content).decode("ascii"), "encoding": "base64"}
        return (await self.call(client, "POST", f"/repos/{self.repo}/git/blobs", json=payload)).json()["sha"]

    async def raw(self, client: httpx.AsyncClient, path: str) -> bytes:
        """Скачивает файл бэкапа как есть, без обёртки API."""
        response = await client.get(
            f"{API}/repos/{self.repo}/contents/{path}",
            headers={**self.headers(), "Accept": "application/vnd.github.raw"},
            params={"ref": "main"},
        )
        if response.status_code >= 400:
            raise GithubError(f"GitHub GET {path} {response.status_code}: {response.text[:200]}")
        return response.content

    async def sync(self, days: dict[date, dict | None], documents: dict) -> int:
        """Собирает новый коммит из изменённых дней, документов и фото."""
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            await self.repo_info(client)
            parent, base_tree = await self.head(client)
            if parent is None:
                # The Git Data API refuses blobs until the repo has its first commit.
                await self.call(
                    client,
                    "PUT",
                    f"/repos/{self.repo}/contents/README.md",
                    json={"message": "AnemoBook backup", "content": base64.b64encode(README.encode("utf-8")).decode("ascii")},
                )
                parent, base_tree = await self.head(client)
            existing = await self.tree_paths(client, base_tree) if base_tree else set()
            entries: list[dict] = []
            written = 0

            async def put(path: str, content: bytes) -> None:
                """Добавляет или заменяет файл в будущем коммите."""
                entries.append({"path": path, "mode": "100644", "type": "blob", "sha": await self.blob(client, content)})

            def drop(path: str) -> None:
                """Помечает файл на удаление, если он есть в текущем дереве."""
                if path in existing:
                    entries.append({"path": path, "mode": "100644", "type": "blob", "sha": None})

            if "README.md" not in existing:
                await put("README.md", README.encode("utf-8"))
            for day, payload in sorted(days.items()):
                path = f"days/{day.isoformat()}.json"
                if payload is None:
                    drop(path)
                else:
                    await put(path, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
                    written += 1
            for filename, key in DOCUMENT_FILES.items():
                if key in documents:
                    await put(filename, json.dumps(documents[key], ensure_ascii=False, indent=2).encode("utf-8"))
            if "menu" in documents and "_presets.json" in existing:
                drop("_presets.json")
            if "photos" in documents:
                keep: set[str] = set()
                index = []
                for item in documents["photos"] or []:
                    mime_type = str(item.get("mime_type") or "")
                    name = str(item.get("name") or "")
                    try:
                        data = base64.b64decode(str(item.get("data") or ""), validate=True)
                    except (ValueError, TypeError):
                        continue
                    if not name or mime_type not in PHOTO_EXT or not data:
                        continue
                    path = photo_name(name, mime_type)
                    keep.add(path)
                    await put(path, data)
                    index.append({"name": name, "mime_type": mime_type, "file": path})
                await put("photos/index.json", json.dumps(index, ensure_ascii=False, indent=2).encode("utf-8"))
                for path in existing:
                    if path.startswith("photos/") and path not in keep and path != "photos/index.json":
                        drop(path)
            if not entries:
                return 0
            tree_body: dict = {"tree": entries}
            if base_tree:
                tree_body["base_tree"] = base_tree
            tree = (await self.call(client, "POST", f"/repos/{self.repo}/git/trees", json=tree_body)).json()["sha"]
            if tree == base_tree:
                return written
            stamp = now_tz().strftime("%Y-%m-%d %H:%M")
            commit_body: dict = {"message": f"AnemoBook backup {stamp}", "tree": tree, "parents": [parent] if parent else []}
            commit = (await self.call(client, "POST", f"/repos/{self.repo}/git/commits", json=commit_body)).json()["sha"]
            if parent:
                await self.call(client, "PATCH", f"/repos/{self.repo}/git/refs/heads/main", json={"sha": commit})
            else:
                await self.call(client, "POST", f"/repos/{self.repo}/git/refs", json={"ref": "refs/heads/main", "sha": commit})
            return written

    async def fetch_all(self) -> tuple[dict[date, dict], dict]:
        """Читает дни, документы и фото из репозитория для восстановления."""
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            await self.repo_info(client)
            _, tree = await self.head(client)
            if not tree:
                return {}, {}
            paths = await self.tree_paths(client, tree)
            days: dict[date, dict] = {}
            for path in sorted(paths):
                if not path.startswith("days/"):
                    continue
                day = day_from_name(path.removeprefix("days/"))
                if day is None:
                    continue
                days[day] = json.loads((await self.raw(client, path)).decode("utf-8"))
            documents: dict = {}
            for filename, key in DOCUMENT_FILES.items():
                if filename in paths:
                    documents[key] = json.loads((await self.raw(client, filename)).decode("utf-8"))
            if "photos/index.json" in paths:
                photos = []
                for item in json.loads((await self.raw(client, "photos/index.json")).decode("utf-8")):
                    photo_path = str(item.get("file") or "")
                    mime_type = str(item.get("mime_type") or EXT_MIME.get(photo_path.rsplit(".", 1)[-1], ""))
                    if photo_path not in paths or mime_type not in PHOTO_EXT:
                        continue
                    photos.append({"name": item.get("name"), "mime_type": mime_type, "data": base64.b64encode(await self.raw(client, photo_path)).decode("ascii")})
                documents["photos"] = photos
            return days, documents


@dataclass
class GithubStatus:
    """Что настройки показывают про GitHub: включён ли бэкап, последняя удача и очередь."""

    enabled: bool
    last_success_at: datetime | None = None
    last_error: str = ""
    pending_days: int = 0


class GithubBackup:
    """Коммитит зеркала в закрытый репозиторий в фоне, так же как Drive выгружает файлы."""

    def __init__(self) -> None:
        """Включает GitHub, только если задан репозиторий и на диске лежит токен."""
        settings = get_settings()
        self.enabled = bool(settings.github_backup_repo) and Path(settings.github_token_path).is_file()
        self.client = GithubClient(settings.github_token_path, settings.github_backup_repo) if self.enabled else None
        self.status = GithubStatus(self.enabled)
        self._days: dict[date, dict | None] = {}
        self._documents: dict = {}
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        """Запускает фоновую выгрузку, чтобы коммит не задерживал ответ API."""
        if self.enabled and self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """Останавливает фоновую выгрузку при выключении сервера."""
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def fetch_all(self) -> tuple[dict[date, dict], dict]:
        """Читает бэкап с GitHub для восстановления."""
        if not self.enabled or self.client is None:
            raise GithubError("GitHub-бэкап не настроен на сервере")
        return await self.client.fetch_all()

    def enqueue(self, days: dict[date, dict | None], documents: dict) -> None:
        """Кладёт дни в очередь на коммит. Повтор того же дня заменяет предыдущую версию."""
        if not self.enabled:
            return
        self._days.update(days)
        self._documents.update(documents)
        self.status.pending_days = len(self._days)
        self._wake.set()

    async def _run(self) -> None:
        """Ждёт очередь и коммитит её. При ошибке возвращает дни обратно и пробует позже."""
        while True:
            await self._wake.wait()
            self._wake.clear()
            await asyncio.sleep(DEBOUNCE)
            self._wake.clear()
            days, documents = self._days, self._documents
            self._days, self._documents = {}, {}
            started = time.perf_counter()
            try:
                written = await self.client.sync(days, documents)
            except Exception as exc:
                if not self.status.last_error:
                    log_event("app", "warning", "GitHub: выгрузка не удалась", str(exc)[:300], {"Дней в очереди": len(days), "Повтор": "раз в минуту"})
                for day, payload in days.items():
                    self._days.setdefault(day, payload)
                for key, payload in documents.items():
                    self._documents.setdefault(key, payload)
                self.status.last_error = str(exc)[:300]
                self.status.pending_days = len(self._days)
                await asyncio.sleep(60)
                self._wake.set()
                continue
            elapsed = (time.perf_counter() - started) * 1000
            if self.status.last_error:
                log_event("app", "info", "GitHub: связь восстановлена", "Очередь выгружена после ошибки", duration_ms=elapsed)
            log_event("app", "info", f"GitHub: выгружено дней — {written}", ", ".join(day.isoformat() for day in sorted(days)[:10]), {}, elapsed)
            self.status.last_success_at = now_tz()
            self.status.last_error = ""
            self.status.pending_days = len(self._days)
