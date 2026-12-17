"""One-time Google sign-in so backups are saved on the user's Drive quota."""

from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/drive"]
ROOT = Path(__file__).resolve().parents[2]
CLIENT = ROOT / "secrets" / "oauth_client.json"
TOKEN = ROOT / "secrets" / "token.json"


def main() -> None:
    if not CLIENT.is_file():
        raise SystemExit(f"Нет файла {CLIENT}")
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT), SCOPES)
    credentials = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    TOKEN.write_text(credentials.to_json(), encoding="utf-8")
    print(f"Сохранено: {TOKEN}")


if __name__ == "__main__":
    main()
