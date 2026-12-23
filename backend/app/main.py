"""Точка входа сервера: запуск, расписание бэкапов, вход и раздача интерфейса."""

import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.auth import PUBLIC_PATHS, auth_enabled, is_authenticated
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.logs import router as logs_router
from app.api.products import router as products_router
from app.api.router import router
from app.api.system import router as system_router
from app.core.config import get_settings
from app.core.timeutil import ZONE, cron_hours, today_in_zone
from app.db.backup import backup_engine, init_backup_schema
from app.db.session import SessionLocal, dev_engine, dev_mode, engine
from app.services import applog, gemini, network, product_images
from app.services.dev_seed import ensure_dev_data
from app.services.gdrive import DriveBackup
from app.services.github_backup import GithubBackup
from app.services.mirror import MirrorService
from app.services.repository import count_entries, ensure_settings, sync_current_weight
from app.services.telegram import TelegramBot

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
# httpx logs full request URLs at INFO, and a direct Telegram URL contains the bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

DEV_HEADER = "x-dev-mode"

drive_backup = DriveBackup()
github_backup = GithubBackup()
mirror_service = MirrorService(drive_backup, github_backup)
telegram_bot = TelegramBot(mirror_service)
db_log_handler = applog.DatabaseLogHandler()


async def refresh_norms() -> None:
    """Пересчитывает нормы по последнему весу и возрасту. Вызывается при старте и каждую полночь."""
    try:
        async with SessionLocal() as session:
            changed = await sync_current_weight(session)
            await session.commit()
        if changed:
            applog.log_event("app", "info", "Нормы пересчитаны", "по весу и возрасту")
            await mirror_service.push_dates([today_in_zone()])
    except Exception as exc:
        applog.log_event("app", "error", "Не пересчитал нормы", f"{type(exc).__name__}: {exc}"[:300], applog.error_details(exc))


async def prepare_storage() -> None:
    """Готовит базы при старте. Пустую основную базу восстанавливает из резервной, иначе с GitHub, иначе с Drive."""
    async with SessionLocal() as session:
        await ensure_settings(session)
        empty = await count_entries(session) == 0
    mirrored = 0
    try:
        await init_backup_schema()
        mirrored, _ = await mirror_service.mirror_stats()
    except Exception as exc:
        applog.log_event("app", "error", "Резервная база недоступна", str(exc)[:300], applog.error_details(exc))
    if not empty:
        return
    if mirrored:
        applog.log_event("app", "warning", "Основная база пуста — восстанавливаю из резервной", f"Дней в зеркале: {mirrored}")
        restored = await mirror_service.restore_all()
        if restored.status == "success":
            return
    if github_backup.enabled:
        applog.log_event("app", "warning", "Основная база пуста — восстанавливаю с GitHub", "")
        restored = await mirror_service.restore_from_github()
        if restored.status == "success":
            return
    if drive_backup.enabled:
        # GitHub is missing, empty or unreadable: the Drive copy is the next source.
        applog.log_event("app", "warning", "Основная база пуста — восстанавливаю с Google Drive", "")
        await mirror_service.restore_from_drive()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Запускает фоновые службы при старте и останавливает их при выключении."""
    app.state.mirror = mirror_service
    app.state.telegram = telegram_bot
    app.state.drive = drive_backup
    app.state.github = github_backup
    applog.writer.start()
    logging.getLogger().addHandler(db_log_handler)
    if not auth_enabled():
        applog.log_event("app", "warning", "Вход без пароля", "AUTH_PASSWORD пуст — API открыт без логина")
    drive_backup.start()
    github_backup.start()
    logger.info("google drive backup %s", "enabled" if drive_backup.enabled else "disabled (no token or folder id)")
    logger.info("github backup %s", "enabled" if github_backup.enabled else "disabled (no token or repo)")
    await prepare_storage()
    await refresh_norms()
    try:
        await network.load()
    except Exception as exc:
        applog.log_event("app", "error", "Не прочитал режим прокси, беру значение по умолчанию", str(exc)[:300], applog.error_details(exc))
    product_images.finder.start()
    telegram_bot.start()
    settings = get_settings()
    scheduler = AsyncIOScheduler(timezone=ZONE)
    scheduler.add_job(
        mirror_service.scheduled,
        CronTrigger(hour=cron_hours(settings.sync_interval_hours), minute=0, timezone=ZONE),
        id="backup-mirror",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        mirror_service.scheduled_inbox,
        CronTrigger(minute=15, timezone=ZONE),
        id="drive-inbox",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=3600,
    )
    scheduler.add_job(refresh_norms, CronTrigger(hour=0, minute=0, timezone=ZONE), id="norms", replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=3600)
    scheduler.add_job(
        telegram_bot.scheduled_report,
        CronTrigger(hour=0, minute=0, timezone=ZONE),
        id="telegram-report",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=900,
    )
    scheduler.start()
    logger.info("backup mirror scheduled at hours %s", cron_hours(settings.sync_interval_hours))
    applog.log_event(
        "app",
        "info",
        "Сервер запущен",
        details={
            "Вход по паролю": "включён" if auth_enabled() else "выключен",
            "Google Drive": "включён" if drive_backup.enabled else "не настроен",
            "GitHub": "включён" if github_backup.enabled else "не настроен",
            "Режим прокси": "включён" if network.proxy_wanted() else "выключен",
            "Gemini": ("через прокси" if network.use_proxy() else "напрямую") if gemini.configured() else "не настроен",
            "Модели чата": settings.gemini_models_smart,
            "Модели фоновых задач": settings.gemini_models_light,
            "Telegram-бот": "включён" if telegram_bot.enabled else "не настроен",
            "Бэкап, часы": cron_hours(settings.sync_interval_hours),
        },
    )
    try:
        yield
    finally:
        applog.log_event("app", "info", "Сервер остановлен")
        scheduler.shutdown(wait=False)
        await product_images.finder.stop()
        await telegram_bot.stop()
        await drive_backup.stop()
        await github_backup.stop()
        logging.getLogger().removeHandler(db_log_handler)
        await applog.writer.stop()
        await engine.dispose()
        await dev_engine.dispose()
        await backup_engine.dispose()


app = FastAPI(title="AnemoBook", lifespan=lifespan)


@app.middleware("http")
async def require_login(request: Request, call_next):
    """Закрывает API без сессии и включает тестовую схему, если запрос пришёл с заголовком DEV-режима."""
    path = request.url.path.rstrip("/") or "/"
    if request.method != "OPTIONS" and path.startswith("/api") and path not in PUBLIC_PATHS and not is_authenticated(request):
        return JSONResponse({"detail": "Требуется вход"}, status_code=401)
    if request.headers.get(DEV_HEADER) != "1" or path in PUBLIC_PATHS:
        return await call_next(request)
    token = dev_mode.set(True)
    try:
        await ensure_dev_data()
        return await call_next(request)
    finally:
        dev_mode.reset(token)


@app.middleware("http")
async def log_failures(request: Request, call_next):
    """Пишет необработанную ошибку запроса в журнал событий и отвечает общей ошибкой сервера."""
    started = time.perf_counter()
    try:
        return await call_next(request)
    except Exception as exc:
        applog.log_event(
            "app",
            "error",
            f"Ошибка сервера: {request.method} {request.url.path}",
            f"{type(exc).__name__}: {exc}"[:300],
            applog.error_details(exc),
            (time.perf_counter() - started) * 1000,
        )
        return JSONResponse({"detail": "Внутренняя ошибка сервера — подробности в журнале событий"}, status_code=500)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth_router, prefix="/api")
app.include_router(router, prefix="/api")
app.include_router(chat_router, prefix="/api")
app.include_router(logs_router, prefix="/api")
app.include_router(products_router, prefix="/api")
app.include_router(system_router, prefix="/api")

if get_settings().frontend_dist and Path(get_settings().frontend_dist, "index.html").is_file():
    app.mount("/", StaticFiles(directory=get_settings().frontend_dist, html=True), name="frontend")
