from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    tz: str = "Asia/Qyzylorda"
    database_url: str = "postgresql+asyncpg://nutrition_user:strong_password@localhost:5432/nutrition_db"
    google_credentials_path: str = "./secrets/credentials.json"
    gdrive_inbox_folder_id: str = ""
    gdrive_backups_folder_id: str = ""
    gdrive_photos_folder_id: str = ""
    media_dir: str = ""
    sync_interval_hours: int = 8
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_image_model: str = "gemini-2.5-flash-image"


@lru_cache
def get_settings() -> Settings:
    return Settings()
