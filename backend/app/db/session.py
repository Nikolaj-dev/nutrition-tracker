"""Подключения к основной базе и переключение на тестовую схему dev.

Запросы с заголовком X-Dev-Mode читают и пишут схему dev, остальные — обычную public.
"""

from collections.abc import AsyncIterator
from contextvars import ContextVar

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

DEV_SCHEMA = "dev"

settings = get_settings()
engine = create_async_engine(settings.database_url, pool_pre_ping=True)
dev_engine = create_async_engine(
    settings.database_url,
    pool_pre_ping=True,
    connect_args={"server_settings": {"search_path": DEV_SCHEMA}},
)
_main_sessions = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
_dev_sessions = async_sessionmaker(dev_engine, expire_on_commit=False, class_=AsyncSession)

dev_mode: ContextVar[bool] = ContextVar("dev_mode", default=False)


def MainSessionLocal() -> AsyncSession:
    """Сессия настоящей схемы. Нужна настройкам сервера, которые не должны зависеть от DEV-режима."""
    return _main_sessions()


def SessionLocal() -> AsyncSession:
    """Сессия текущей схемы: dev, если запрос пришёл в DEV-режиме, иначе основная."""
    return (_dev_sessions if dev_mode.get() else _main_sessions)()


async def get_session() -> AsyncIterator[AsyncSession]:
    """Сессия для обработчика FastAPI. Закрывается после ответа."""
    async with SessionLocal() as session:
        yield session
