"""Таблицы основной базы: журнал питания, вес, каталог, чат и служебные записи."""

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, Index, Integer, LargeBinary, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserSettings(Base):
    """Единственная строка целей. Нормы считаются из веса и вручную не задаются."""

    __tablename__ = "user_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    daily_calorie_target: Mapped[int] = mapped_column(Integer, default=2200)
    calorie_corridor_min: Mapped[int] = mapped_column(Integer, default=1900)
    maintenance_calories: Mapped[int] = mapped_column(Integer, default=2650)
    daily_water_target_ml: Mapped[int] = mapped_column(Integer, default=2100)
    protein_target_g: Mapped[int] = mapped_column(Integer, default=130)
    fat_target_g: Mapped[int] = mapped_column(Integer, default=65)
    carbs_target_g: Mapped[int] = mapped_column(Integer, default=210)
    fiber_target_g: Mapped[int] = mapped_column(Integer, default=30)
    current_weight_kg: Mapped[float] = mapped_column(Float, default=95.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class NutritionEntry(Base):
    """Одна съеденная или выпитая порция. Из этих строк собираются день, аналитика и бэкап."""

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
    calories_dev: Mapped[float] = mapped_column(Float, default=0)
    protein: Mapped[float] = mapped_column(Float)
    fat: Mapped[float] = mapped_column(Float)
    carbs: Mapped[float] = mapped_column(Float)
    fiber: Mapped[float] = mapped_column(Float, default=0)
    water_ml: Mapped[float] = mapped_column(Float, default=0)
    raw_json: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WaterLog(Base):
    """Вода, долитая кнопками за день, сверх воды из еды и напитков."""

    __tablename__ = "water_logs"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    extra_ml: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WeightLog(Base):
    """Замер веса за день. Последний замер задаёт текущий вес и пересчёт норм."""

    __tablename__ = "weight_logs"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    weight_kg: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class HiddenDefault(Base):
    """Ключ блюда из файла плана, которое убрали из меню. Свои блюда сюда не попадают."""

    __tablename__ = "hidden_defaults"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)


class Dish(Base):
    """Сохранённая порция, которую можно одним нажатием добавить в журнал."""

    __tablename__ = "menu"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(300))
    entry_type: Mapped[str] = mapped_column(String(16))
    amount_text: Mapped[str] = mapped_column(String(200), default="")
    grams_est: Mapped[float] = mapped_column(Float, default=0)
    calories: Mapped[float] = mapped_column(Float, default=0)
    calories_dev: Mapped[float] = mapped_column(Float, default=0)
    protein: Mapped[float] = mapped_column(Float, default=0)
    fat: Mapped[float] = mapped_column(Float, default=0)
    carbs: Mapped[float] = mapped_column(Float, default=0)
    fiber: Mapped[float] = mapped_column(Float, default=0)
    water_ml: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Product(Base):
    """Карточка продукта: одно название в журнале, синонимы и картинка."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(300), unique=True)
    key: Mapped[str] = mapped_column(String(300), unique=True)
    entry_type: Mapped[str] = mapped_column(String(16), default="food")
    aliases: Mapped[list] = mapped_column(JSONB, default=list)
    # The illustration's Iconify name ("fluent-emoji-flat:hot-beverage"); empty for user photos.
    image_ref: Mapped[str] = mapped_column(String(200), default="")
    image: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    image_type: Mapped[str] = mapped_column(String(32), default="")
    image_source: Mapped[str] = mapped_column(String(16), default="")
    image_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ChatMessage(Base):
    """Реплика чата с Gemini. Само фото не хранится, только признак, что оно было."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    role: Mapped[str] = mapped_column(String(8))
    text: Mapped[str] = mapped_column(Text)
    has_photo: Mapped[bool] = mapped_column(Boolean, default=False)
    consumed_date: Mapped[date] = mapped_column(Date)
    items: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AppLog(Base):
    """Событие журнала: запуск, ошибка, запрос к Gemini или прокси. Хранится 30 дней."""

    __tablename__ = "app_logs"
    __table_args__ = (Index("ix_app_logs_source_id", "source", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    source: Mapped[str] = mapped_column(String(16))
    level: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text, default="")
    # [[key, value], ...]: a list keeps the display order that a JSONB object would sort away.
    details: Mapped[list] = mapped_column(JSONB, default=list)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AppOption(Base):
    """Серверный переключатель из настроек, например режим прокси. Всегда читается из основной схемы."""

    __tablename__ = "app_options"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SyncLog(Base):
    """Итог импорта, бэкапа или восстановления. Показывается в истории операций."""

    __tablename__ = "sync_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sync_type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    items_processed: Mapped[int] = mapped_column(Integer)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
