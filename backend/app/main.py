import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.auth import PUBLIC_PATHS, auth_enabled, is_authenticated
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.router import router
from app.core.config import get_settings
from app.core.timeutil import ZONE, cron_hours
from app.db.backup import backup_engine, init_backup_schema
from app.db.session import SessionLocal, dev_engine, dev_mode, engine
from app.services.dev_seed import ensure_dev_data
from app.services.gdrive import DriveBackup
from app.services.mirror import MirrorService
from app.services.repository import count_entries, ensure_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)

DEV_HEADER = "x-dev-mode"

drive_backup = DriveBackup()
mirror_service = MirrorService(drive_backup)


async def prepare_storage() -> None:
    async with SessionLocal() as session:
        await ensure_settings(session)
        empty = await count_entries(session) == 0
    try:
        await init_backup_schema()
        mirrored, _ = await mirror_service.mirror_stats()
    except Exception:
        logger.exception("backup database is unavailable")
        return
    if empty and mirrored:
        logger.info("main database is empty, restoring %s days from backup database", mirrored)
        await mirror_service.restore_all()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.mirror = mirror_service
    if not auth_enabled():
        logger.warning("AUTH_PASSWORD is empty: the API is open without login")
    drive_backup.start()
    logger.info("google drive backup %s", "enabled" if drive_backup.enabled else "disabled (no token or folder id)")
    await prepare_storage()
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
    scheduler.start()
    logger.info("backup mirror scheduled at hours %s", cron_hours(settings.sync_interval_hours))
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)
        await drive_backup.stop()
        await engine.dispose()
        await dev_engine.dispose()
        await backup_engine.dispose()


app = FastAPI(title="Nutrition Tracker", lifespan=lifespan)


@app.middleware("http")
async def require_login(request: Request, call_next):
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
