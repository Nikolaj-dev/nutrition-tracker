from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    tz: str = "Asia/Qyzylorda"
    database_url: str = "postgresql+asyncpg://nutrition_user:strong_password@localhost:5432/nutrition_db"
    backup_database_url: str = "postgresql+asyncpg://backup_user:backup_password@localhost:5433/nutrition_backups"
    sync_interval_hours: int = 8
    # An empty password disables the login screen (local development only).
    auth_username: str = "admin"
    auth_password: str = ""
    auth_secret: str = ""
    auth_session_days: int = 30
    auth_cookie_secure: bool = False
    # Gemini is called through the proxy when GEMINI_PROXY_URL is set (the server's own region is blocked).
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_proxy_url: str = ""
    gemini_proxy_token: str = ""
    # Google Drive backups use a user OAuth token: a service account has no storage quota in a personal Drive.
    google_token_path: str = "./secrets/token.json"
    gdrive_backups_folder_id: str = ""
    # Telegram is blocked in the server's region: the bot talks to it through the same Vercel proxy as Gemini.
    telegram_bot_token: str = ""
    telegram_allowed_users: str = ""
    # Local run without nginx (start.bat): the backend serves the built frontend from this folder.
    frontend_dist: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
