import io
import json
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaInMemoryUpload, MediaIoBaseDownload

from app.services.photos import MAX_IMAGE_BYTES, sniff_image

SCOPES = ["https://www.googleapis.com/auth/drive"]
FOLDER_MIME = "application/vnd.google-apps.folder"
QUOTA_MESSAGE = (
    "Сервисный аккаунт не может создавать файлы на обычном Google Диске: у него нет своего места. "
    "Чтение Inbox при этом работает. Чтобы записывать бэкапы, один раз войдите своим Google-аккаунтом: "
    "положите секрет OAuth в secrets/oauth_client.json и запустите авторизацию, появится secrets/token.json."
)


class DriveNotConfigured(RuntimeError):
    pass


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def token_path_for(credentials_path: Path) -> Path:
    return credentials_path.with_name("token.json")


def load_credentials(credentials_path: Path):
    token_path = token_path_for(credentials_path)
    if token_path.is_file():
        credentials = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        if credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
        if not credentials.valid:
            raise DriveNotConfigured("Токен Google недействителен. Запустите авторизацию ещё раз.")
        return credentials
    if not credentials_path.is_file():
        raise DriveNotConfigured("Не найден файл ключа сервисного аккаунта")
    return service_account.Credentials.from_service_account_file(str(credentials_path), scopes=SCOPES)


def raise_if_storage_quota(exc: Exception) -> None:
    text = str(exc)
    if "storageQuotaExceeded" in text or "do not have storage quota" in text:
        raise RuntimeError(QUOTA_MESSAGE) from exc


class DriveClient:
    def __init__(self, credentials):
        self.service = build("drive", "v3", credentials=credentials, cache_discovery=False)

    def _run(self, request):
        try:
            return request.execute()
        except HttpError as exc:
            raise_if_storage_quota(exc)
            raise

    def _list(self, query: str) -> list[dict]:
        files: list[dict] = []
        token = None
        while True:
            request = self.service.files().list(
                q=query,
                fields="nextPageToken, files(id, name, mimeType)",
                pageSize=200,
                pageToken=token,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
            response = self._run(request)
            files.extend(response.get("files", []))
            token = response.get("nextPageToken")
            if not token:
                return files

    def list_children(self, folder_id: str) -> list[dict]:
        return self._list(f"'{_escape(folder_id)}' in parents and trashed = false")

    def download_text(self, file_id: str) -> str:
        request = self.service.files().get_media(fileId=file_id, supportsAllDrives=True)
        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        return buffer.getvalue().decode("utf-8-sig")

    def download_image(self, file_id: str) -> tuple[bytes, str]:
        meta = self.service.files().get(fileId=file_id, fields="mimeType,size", supportsAllDrives=True).execute()
        declared = str(meta.get("mimeType") or "")
        if declared.startswith("application/vnd.google-apps"):
            raise ValueError("Ссылка ведёт не на файл изображения")
        size = int(meta.get("size") or 0)
        if size > MAX_IMAGE_BYTES:
            raise ValueError("Фото больше 8 МБ")
        request = self.service.files().get_media(fileId=file_id, supportsAllDrives=True)
        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
            if buffer.tell() > MAX_IMAGE_BYTES:
                raise ValueError("Фото больше 8 МБ")
        data = buffer.getvalue()
        if not data:
            raise ValueError("Пустой файл фото")
        return data, sniff_image(data, declared)

    def delete_file(self, file_id: str) -> None:
        self.service.files().delete(fileId=file_id, supportsAllDrives=True).execute()

    def ensure_folder(self, parent_id: str, name: str) -> str:
        for child in self.list_children(parent_id):
            if child["name"] == name and child["mimeType"] == FOLDER_MIME:
                return child["id"]
        created = self._run(
            self.service.files().create(
                body={"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]},
                fields="id",
                supportsAllDrives=True,
            )
        )
        return created["id"]

    def upsert_text(self, parent_id: str, name: str, content: str) -> str:
        return self.upsert_bytes(parent_id, name, content.encode("utf-8"), "application/json")

    def upsert_bytes(self, parent_id: str, name: str, content: bytes, mime_type: str) -> str:
        media = MediaInMemoryUpload(content, mimetype=mime_type, resumable=False)
        existing = next(
            (
                child
                for child in self.list_children(parent_id)
                if child["name"] == name and child["mimeType"] != FOLDER_MIME
            ),
            None,
        )
        if existing:
            updated = self._run(
                self.service.files().update(
                    fileId=existing["id"],
                    media_body=media,
                    supportsAllDrives=True,
                    fields="id",
                )
            )
            return updated["id"]
        created = self._run(
            self.service.files().create(
                body={"name": name, "parents": [parent_id]},
                media_body=media,
                fields="id",
                supportsAllDrives=True,
            )
        )
        return created["id"]

    def list_json_files(self, folder_id: str) -> list[dict]:
        files = [
            child
            for child in self.list_children(folder_id)
            if child["mimeType"] != FOLDER_MIME and child["name"].lower().endswith(".json")
        ]
        return sorted(files, key=lambda item: item["name"])

    def collect_backup_payloads(self, root_id: str) -> list[tuple[str, dict]]:
        payloads: list[tuple[str, dict]] = []
        months = [child for child in self.list_children(root_id) if child["mimeType"] == FOLDER_MIME]
        months.sort(key=lambda item: item["name"])
        for month in months:
            weeks = [child for child in self.list_children(month["id"]) if child["mimeType"] == FOLDER_MIME]
            weeks.sort(key=lambda item: item["name"])
            for week in weeks:
                for file in self.list_json_files(week["id"]):
                    payloads.append((file["name"], json.loads(self.download_text(file["id"]))))
        return payloads
