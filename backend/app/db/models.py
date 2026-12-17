from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, Index, Integer, LargeBinary, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserSettings(Base):
    __tablename__ = "user_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    daily_calorie_target: Mapped[int] = mapped_column(Integer, default=2100)
    maintenance_calories: Mapped[int] = mapped_column(Integer, default=2650)
    daily_water_target_ml: Mapped[int] = mapped_column(Integer, default=2500)
    current_weight_kg: Mapped[float] = mapped_column(Float, default=95.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class NutritionEntry(Base):
    __tablename__ = "nutrition_entries"
    __table_args__ = (Index("ix_nutrition_entries_consumed_date", "consumed_date"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_date: Mapped[date] = mapped_column(Date)
    entry_type: Mapped[str] = mapped_column(String(16))
    item_name: Mapped[str] = mapped_column(String(300))
    amount_text: Mapped[str] = mapped_column(String(200))
    grams_est: Mapped[float] = mapped_column(Float)
    calories: Mapped[float] = mapped_column(Float)
    protein: Mapped[float] = mapped_column(Float)
    fat: Mapped[float] = mapped_column(Float)
    carbs: Mapped[float] = mapped_column(Float)
    photo_file_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw_json: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FoodPhoto(Base):
    __tablename__ = "food_photos"

    file_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    mime_type: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SyncLog(Base):
    __tablename__ = "sync_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sync_type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    items_processed: Mapped[int] = mapped_column(Integer)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
