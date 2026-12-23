"""Настройки сервера из переменных окружения и файла .env."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Все параметры запуска: базы, вход, Gemini, Drive, GitHub и Telegram."""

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
    # A key from a second Google project (another account) has its own free quota; it is tried when the first is exhausted.
    gemini_api_key_2: str = ""
    # How many keys the Vercel proxy holds (GEMINI_API_KEY, GEMINI_API_KEY_2) for proxy mode.
    gemini_proxy_keys: int = 1
    # Models in priority order; on quota (429), overload (503) or a retired model (404) the next one answers.
    # smart: chat, photos and voice; light: icon picking and short phrases for the bot.
    gemini_models_smart: str = "gemini-3-flash-preview,gemini-4-helium,gemini-3.6-flash,gemini-3.5-flash,gemini-3.5-flash-lite,gemini-flash-lite-latest"
    gemini_models_light: str = "gemini-3.5-flash-lite,gemini-flash-lite-latest,gemini-3.1-flash-lite,gemini-3-flash-preview,gemini-4-helium"
    gemini_proxy_url: str = ""
    gemini_proxy_token: str = ""
    # Google Drive backups use a user OAuth token: a service account has no storage quota in a personal Drive.
    google_token_path: str = "./secrets/token.json"
    gdrive_backups_folder_id: str = ""
    # Private GitHub repo for the same JSON and product photos; the token file is git-ignored.
    github_backup_repo: str = ""
    github_token_path: str = "./secrets/github_token"
    # Telegram is blocked in the server's region: the bot talks to it through the same Vercel proxy as Gemini.
    telegram_bot_token: str = ""
    telegram_allowed_users: str = ""
    # Local run without nginx (start.bat): the backend serves the built frontend from this folder.
    frontend_dist: str = ""


@lru_cache
def get_settings() -> Settings:
    """Один экземпляр настроек на процесс: повторное чтение .env не нужно."""
    return Settings()
