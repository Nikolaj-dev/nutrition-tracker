"""Журнал событий сервера, Gemini и прокси за последние сутки."""

from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response
from sqlalchemy import delete, func, select

from app.core.config import get_settings
from app.core.timeutil import iso_seconds, now_tz
from app.db.models import AppLog
from app.db.session import MainSessionLocal
from app.services import gemini, gemini_models, network
from app.services.applog import details_of

router = APIRouter(prefix="/logs")

Source = Literal["app", "gemini", "proxy"]
SUMMARY_WINDOW = timedelta(hours=24)
SUMMARY_ROWS = 2000


def log_payload(row: AppLog) -> dict:
    """Одно событие для экрана журнала. Служебные поля с подчёркиванием наружу не отдаёт."""
    return {
        "id": row.id,
        "created_at": iso_seconds(row.created_at),
        "source": row.source,
        "level": row.level,
        "title": row.title,
        "message": row.message,
        "details": [[key, value] for key, value in details_of(row).items() if not key.startswith("_")],
        "duration_ms": row.duration_ms,
    }


def average(values: list[float]) -> int | None:
    """Среднее по списку длительностей. Пустой список даёт пустое значение, а не ноль."""
    return round(sum(values) / len(values)) if values else None


def summarize(source: str, rows: list[AppLog]) -> dict:
    """Сводка за сутки: сколько событий, ошибок и какая средняя длительность. Для Gemini и прокси добавляет свои поля."""
    timed = [row.duration_ms for row in rows if row.duration_ms is not None]
    summary = {
        "total": len(rows),
        "errors": sum(row.level == "error" for row in rows),
        "warnings": sum(row.level == "warning" for row in rows),
        "avg_ms": average(timed),
        "last_at": iso_seconds(rows[0].created_at) if rows else None,
    }
    settings = get_settings()
    details = [details_of(row) for row in rows]
    if source == "gemini":
        summary["tokens"] = sum(int(item.get("_tokens") or 0) for item in details)
        summary["model"] = gemini_models.summary()
        summary["configured"] = gemini.configured()
    if source == "proxy":
        overhead = [float(item["Прокси и сеть, мс"]) for item in details if isinstance(item.get("Прокси и сеть, мс"), (int, float))]
        latest = rows[0] if rows else None
        summary["avg_overhead_ms"] = average(overhead)
        summary["region"] = details[0].get("Регион функции") if details else None
        summary["last_ok"] = latest.level == "info" if latest else None
        summary["enabled"] = network.use_proxy()
        summary["url"] = settings.gemini_proxy_url
    return summary


@router.get("")
async def list_logs(
    source: Source = "app",
    errors_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before: int | None = None,
):
    """Страница событий выбранного источника и сводка за сутки."""
    since = now_tz() - SUMMARY_WINDOW
    async with MainSessionLocal() as session:
        query = select(AppLog).where(AppLog.source == source, AppLog.created_at >= since)
        if errors_only:
            query = query.where(AppLog.level.in_(("warning", "error")))
        if before is not None:
            query = query.where(AppLog.id < before)
        rows = list(await session.scalars(query.order_by(AppLog.id.desc()).limit(limit + 1)))
        recent = list(
            await session.scalars(
                select(AppLog).where(AppLog.source == source, AppLog.created_at >= since).order_by(AppLog.id.desc()).limit(SUMMARY_ROWS)
            )
        )
        badges = dict(
            (await session.execute(
                select(AppLog.source, func.count()).where(AppLog.created_at >= since, AppLog.level == "error").group_by(AppLog.source)
            )).all()
        )
    return {
        "items": [log_payload(row) for row in rows[:limit]],
        "has_more": len(rows) > limit,
        "summary": summarize(source, recent),
        "badges": {name: int(badges.get(name, 0)) for name in ("app", "gemini", "proxy")},
    }


@router.post("/check")
async def check_connection():
    """Проверяет, отвечает ли Gemini с текущей моделью и ключом."""
    return await gemini.check_connection()


@router.delete("", status_code=204)
async def clear_logs(source: Source):
    """Очищает журнал одного источника."""
    async with MainSessionLocal() as session:
        await session.execute(delete(AppLog).where(AppLog.source == source))
        await session.commit()
    return Response(status_code=204)
