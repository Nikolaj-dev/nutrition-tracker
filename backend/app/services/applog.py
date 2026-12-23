"""Журнал событий: пишет в базу пачками, чтобы запись лога не тормозила запрос."""

import asyncio
import contextlib
import logging
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import delete

from app.core.timeutil import now_tz
from app.db.models import AppLog
from app.db.session import MainSessionLocal

SOURCES = ("app", "gemini", "proxy")
LEVELS = ("info", "warning", "error")
RETENTION = timedelta(days=30)
PRUNE_EVERY = 200
BATCH = 50
QUEUE_LIMIT = 2000
# Our own loggers and chatty libraries: their records either are already events or would loop back into the DB.
IGNORED_LOGGERS = ("app.events", "sqlalchemy", "httpx", "httpcore", "uvicorn.access", "apscheduler", "asyncio")

events_logger = logging.getLogger("app.events")
_PY_LEVELS = {"info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}


@dataclass
class Event:
    """Одно событие журнала: источник, уровень, заголовок и подробности для экрана логов."""

    source: str
    level: str
    title: str
    message: str = ""
    details: dict = field(default_factory=dict)
    duration_ms: int | None = None
    created_at: datetime = field(default_factory=now_tz)


class LogWriter:
    """Копит события в памяти и пишет их пачками, чтобы журнал не блокировал запрос."""

    def __init__(self) -> None:
        """Очередь ещё не создана: её поднимает start, когда уже есть цикл событий."""
        self._queue: asyncio.Queue[Event] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task | None = None
        self._written = 0

    def start(self) -> None:
        """Запускает фоновую запись очереди. Вызывается при старте сервера."""
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue(QUEUE_LIMIT)
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """Дописывает очередь и останавливает фоновую запись при выключении сервера."""
        if self._task is None:
            return
        await self._flush()
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    def emit(self, event: Event) -> None:
        """Кладёт событие в очередь из любого потока. Если очередь переполнена, событие теряется, запрос не ждёт."""
        if self._loop is None or self._queue is None or self._loop.is_closed():
            return
        self._loop.call_soon_threadsafe(self._put, event)

    def _put(self, event: Event) -> None:
        """Кладёт событие в очередь, только если в ней ещё есть место."""
        if self._queue is not None and not self._queue.full():
            self._queue.put_nowait(event)

    async def _run(self) -> None:
        """Забирает события из очереди пачками и пишет их в базу."""
        while True:
            first = await self._queue.get()
            batch = [first]
            while len(batch) < BATCH and not self._queue.empty():
                batch.append(self._queue.get_nowait())
            await self._write(batch)

    async def _flush(self) -> None:
        """Пишет всё, что осталось в очереди, перед остановкой."""
        batch = []
        while self._queue is not None and not self._queue.empty():
            batch.append(self._queue.get_nowait())
        if batch:
            await self._write(batch)

    async def _write(self, batch: list[Event]) -> None:
        """Сохраняет пачку событий и время от времени удаляет записи старше срока хранения."""
        try:
            async with MainSessionLocal() as session:
                session.add_all(
                    AppLog(
                        created_at=event.created_at,
                        source=event.source,
                        level=event.level,
                        title=event.title[:200],
                        message=event.message[:4000],
                        details=[[key, value] for key, value in event.details.items()],
                        duration_ms=event.duration_ms,
                    )
                    for event in batch
                )
                self._written += len(batch)
                if self._written >= PRUNE_EVERY:
                    self._written = 0
                    await session.execute(delete(AppLog).where(AppLog.created_at < now_tz() - RETENTION))
                await session.commit()
        except Exception:
            logging.getLogger("app.events").exception("could not store %s log events", len(batch))


writer = LogWriter()


def log_event(source: str, level: str, title: str, message: str = "", details: dict | None = None, duration_ms: float | None = None) -> None:
    """Пишет событие в обычный лог и в журнал приложения. Нужна везде, где действие стоит показать пользователю."""
    events_logger.log(_PY_LEVELS.get(level, logging.INFO), "[%s] %s %s", source, title, message)
    writer.emit(Event(source, level, title, message, details or {}, round(duration_ms) if duration_ms is not None else None))


def details_of(row: AppLog) -> dict:
    """Достаёт подробности события из сохранённых пар. Нужна экрану журнала, чтобы показать поля по порядку."""
    return {pair[0]: pair[1] for pair in row.details or [] if isinstance(pair, list) and len(pair) == 2}


def error_details(exc: BaseException) -> dict:
    """Собирает текст ошибки и хвост traceback. Нужна, чтобы в журнале было видно, где упал сервер."""
    lines = traceback.format_exception(type(exc), exc, exc.__traceback__)
    return {"error": f"{type(exc).__name__}: {exc}"[:500], "traceback": "".join(lines)[-3000:]}


class DatabaseLogHandler(logging.Handler):
    """Переносит предупреждения и ошибки библиотек в журнал приложения."""

    def __init__(self) -> None:
        """Ловит предупреждения и ошибки библиотек, чтобы они попали в журнал приложения."""
        super().__init__(level=logging.WARNING)

    def emit(self, record: logging.LogRecord) -> None:
        """Переносит запись логгера в журнал, если это не наш собственный лог и не шумный клиент."""
        if record.name.startswith(IGNORED_LOGGERS):
            return
        try:
            details = {"logger": record.name}
            if record.exc_info and record.exc_info[1] is not None:
                details.update(error_details(record.exc_info[1]))
            level = "error" if record.levelno >= logging.ERROR else "warning"
            writer.emit(Event("app", level, record.getMessage()[:200], "", details))
        except Exception:
            self.handleError(record)
