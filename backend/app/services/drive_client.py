import io
import json

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaInMemoryUpload, MediaIoBaseDownload

SCOPES = ["https://www.googleapis.com/auth/drive"]
FOLDER_MIME = "application/vnd.google-apps.folder"


class DriveNotConfigured(RuntimeError):
    pass


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


class DriveClient:
    def __init__(self, credentials_path: str):
        credentials = service_account.Credentials.from_service_account_file(credentials_path, scopes=SCOPES)
        self.service = build("drive", "v3", credentials=credentials, cache_discovery=False)

    def _list(self, query: str) -> list[dict]:
        files: list[dict] = []
        token = None
        while True:
            response = (
                self.service.files()
                .list(
                    q=query,
                    fields="nextPageToken, files(id, name, mimeType)",
                    pageSize=200,
                    pageToken=token,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
                .execute()
            )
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

    def delete_file(self, file_id: str) -> None:
        self.service.files().delete(fileId=file_id, supportsAllDrives=True).execute()

    def ensure_folder(self, parent_id: str, name: str) -> str:
        for child in self.list_children(parent_id):
            if child["name"] == name and child["mimeType"] == FOLDER_MIME:
                return child["id"]
        created = (
            self.service.files()
            .create(
                body={"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]},
                fields="id",
                supportsAllDrives=True,
            )
            .execute()
        )
        return created["id"]

    def upsert_text(self, parent_id: str, name: str, content: str) -> str:
        media = MediaInMemoryUpload(content.encode("utf-8"), mimetype="application/json", resumable=False)
        existing = next(
            (
                child
                for child in self.list_children(parent_id)
                if child["name"] == name and child["mimeType"] != FOLDER_MIME
            ),
            None,
        )
        if existing:
            updated = (
                self.service.files()
                .update(fileId=existing["id"], media_body=media, supportsAllDrives=True, fields="id")
                .execute()
            )
            return updated["id"]
        created = (
            self.service.files()
            .create(
                body={"name": name, "parents": [parent_id]},
                media_body=media,
                fields="id",
                supportsAllDrives=True,
            )
            .execute()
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
