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


@lru_cache
def get_settings() -> Settings:
    return Settings()
