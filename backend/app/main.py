import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import router
from app.core.config import get_settings
from app.core.timeutil import ZONE, cron_hours
from app.db.session import SessionLocal, engine
from app.services.repository import count_entries, ensure_settings
from app.services.sync import DriveSyncService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)

sync_service = DriveSyncService()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.sync = sync_service
    async with SessionLocal() as session:
        await ensure_settings(session)
        empty = await count_entries(session) == 0
    if empty and sync_service.configured():
        logger.info("database is empty, restoring from Google Drive")
        try:
            await sync_service.restore_all()
        except Exception:
            logger.exception("startup restore failed")
    settings = get_settings()
    scheduler = AsyncIOScheduler(timezone=ZONE)
    scheduler.add_job(
        sync_service.scheduled,
        CronTrigger(hour=cron_hours(settings.sync_interval_hours), minute=0, timezone=ZONE),
        id="inbox-sync",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=3600,
    )
    scheduler.start()
    logger.info("inbox sync scheduled at hours %s", cron_hours(settings.sync_interval_hours))
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)
        await engine.dispose()


app = FastAPI(title="Nutrition Tracker", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router, prefix="/api")
