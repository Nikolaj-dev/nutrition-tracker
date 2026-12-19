from datetime import date, datetime

from sqlalchemy import Date, DateTime, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.config import get_settings


class BackupBase(DeclarativeBase):
    pass


class DailyMirror(BackupBase):
    __tablename__ = "daily_mirrors"
    __table_args__ = (Index("ix_daily_mirrors_clusters", "month_cluster", "week_cluster"),)

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    month_cluster: Mapped[str] = mapped_column(String(7))
    week_cluster: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSONB)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BackupDocument(BackupBase):
    __tablename__ = "backup_documents"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    payload: Mapped[dict | list] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


backup_engine = create_async_engine(get_settings().backup_database_url, pool_pre_ping=True)
BackupSessionLocal = async_sessionmaker(backup_engine, expire_on_commit=False, class_=AsyncSession)


async def init_backup_schema() -> None:
    async with backup_engine.begin() as connection:
        await connection.run_sync(BackupBase.metadata.create_all)
