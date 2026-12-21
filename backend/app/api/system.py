import asyncio
import time
from collections.abc import Awaitable, Callable

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from app.core.config import get_settings
from app.services import gemini, network
from app.services.product_images import FALLBACK, ICON_URL
from app.services.telegram import TelegramError

router = APIRouter(prefix="/system")

CHECK_SECONDS = 20
CHECK_TIMEOUT = httpx.Timeout(15.0, connect=8.0)
WITHOUT = {
    "gemini": "Чат и Telegram-бот не разберут еду. Записи вручную, пресеты, импорт JSON и вся аналитика работают.",
    "proxy": "В режиме прокси пропадут Gemini и Telegram-бот. Остальное приложение работает.",
    "telegram": "Бот молчит. Всё остальное работает, записывать можно в приложении.",
    "drive": "Копии в облако ждут в очереди и догоняют, когда Drive вернётся. Основная и резервная базы на сервере работают.",
    "iconify": "Новые продукты остаются без иконки, подбор повторится сам. Уже скачанные иконки хранятся в базе.",
}


class NetworkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    use_proxy: bool


@router.get("/network")
async def get_network():
    return network.status()


@router.put("/network")
async def put_network(body: NetworkIn):
    await network.set_proxy(body.use_proxy)
    return network.status()


@router.post("/telegram/report")
async def telegram_report(request: Request):
    """Sends the report for the previous day right away, the same one the bot posts at midnight."""
    bot = request.app.state.telegram
    try:
        sent = await bot.send_report()
    except TelegramError as exc:
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}") from exc
    return {"sent": sent}


@router.post("/telegram/reminder")
async def telegram_reminder(request: Request):
    """Sends the noon reminder right away."""
    try:
        sent = await request.app.state.telegram.send_reminder()
    except TelegramError as exc:
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}") from exc
    return {"sent": sent}


@router.post("/telegram/evening")
async def telegram_evening(request: Request):
    """Sends the 20:00 reminder right away: calories and water left, what to eat."""
    try:
        sent = await request.app.state.telegram.send_evening()
    except TelegramError as exc:
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}") from exc
    return {"sent": sent}


async def probe(service: str, name: str, check: Callable[[], Awaitable[str]] | None, skipped: str = "") -> dict:
    """ok: True/False after a real request, None when the service is not set up or not used in this mode."""
    result = {"id": service, "name": name, "without": WITHOUT[service], "ok": None, "message": skipped, "ms": None}
    if check is None:
        return result
    started = time.perf_counter()
    try:
        result["message"] = await asyncio.wait_for(check(), CHECK_SECONDS)
        result["ok"] = True
    except TimeoutError:
        result["ok"], result["message"] = False, f"не ответил за {CHECK_SECONDS} с"
    except Exception as exc:
        result["ok"], result["message"] = False, (str(exc) or type(exc).__name__)[:300]
    result["ms"] = round((time.perf_counter() - started) * 1000)
    return result


async def check_proxy() -> str:
    async with httpx.AsyncClient(timeout=CHECK_TIMEOUT) as client:
        response = await client.post(f"{network.proxy_base()}/api/proxy")
    # Without the token the proxy answers 401: that alone proves Vercel is up and reachable.
    if response.status_code >= 500:
        raise RuntimeError(f"Vercel ответил {response.status_code}")
    return "отвечает"


async def check_gemini() -> str:
    result = await gemini.check_connection()
    if not result.get("ok"):
        raise RuntimeError(result.get("message") or "нет ответа")
    return ("через прокси" if network.use_proxy() else "напрямую") + f", модель {get_settings().gemini_model}"


async def check_iconify() -> str:
    async with httpx.AsyncClient(timeout=CHECK_TIMEOUT) as client:
        prefix, _, name = FALLBACK["food"].partition(":")
        response = await client.get(ICON_URL.format(set=prefix, name=name))
    if response.status_code != 200:
        raise RuntimeError(f"Iconify ответил {response.status_code}")
    return "отвечает"


@router.post("/check")
async def check_services(request: Request):
    """Pings every external service at once, so the settings screen can show what works right now."""
    status = network.status()
    bot, drive = request.app.state.telegram, request.app.state.drive
    proxy_note = "" if status["use_proxy"] else "режим прокси выключен — не используется"
    results = await asyncio.gather(
        probe("gemini", "Gemini", check_gemini if gemini.configured() else None, gemini.not_configured_reason()),
        probe("proxy", "Прокси Vercel", check_proxy if status["proxy_configured"] else None, "не настроен на сервере"),
        probe("telegram", "Telegram-бот", (lambda: bot.ping(CHECK_TIMEOUT)) if bot.enabled else None, "TELEGRAM_BOT_TOKEN не задан"),
        probe("drive", "Google Drive", (lambda: drive.client.ping(CHECK_TIMEOUT)) if drive.enabled else None, "не настроен на сервере"),
        probe("iconify", "Iconify (иконки)", check_iconify),
    )
    if proxy_note:
        results[1]["message"] = f"{results[1]['message']} · {proxy_note}" if results[1]["message"] else proxy_note
    return {"network": status, "services": list(results)}
