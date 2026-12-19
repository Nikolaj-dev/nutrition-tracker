import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import router
from app.core.config import get_settings
from app.core.timeutil import ZONE, cron_hours
from app.db.backup import backup_engine, init_backup_schema
from app.db.session import SessionLocal, engine
from app.services.mirror import MirrorService
from app.services.repository import count_entries, ensure_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)

mirror_service = MirrorService()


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
        await engine.dispose()
        await backup_engine.dispose()


app = FastAPI(title="Nutrition Tracker", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router, prefix="/api")
