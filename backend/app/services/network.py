from app.core.config import get_settings
from app.core.timeutil import now_tz
from app.db.models import AppOption
from app.db.session import MainSessionLocal
from app.services.applog import log_event

PROXY_KEY = "proxy"
TELEGRAM_API = "https://api.telegram.org"

# None until loaded: then the proxy is used whenever it is configured (the server's original behaviour).
_use_proxy: bool | None = None


def proxy_configured() -> bool:
    settings = get_settings()
    return bool(settings.gemini_proxy_url and settings.gemini_proxy_token)


def proxy_wanted() -> bool:
    return proxy_configured() if _use_proxy is None else _use_proxy


def use_proxy() -> bool:
    """Gemini and Telegram go through Vercel only when the switch is on and the proxy is configured."""
    return proxy_wanted() and proxy_configured()


def proxy_base() -> str:
    return get_settings().gemini_proxy_url.rstrip("/")


async def load() -> None:
    global _use_proxy
    async with MainSessionLocal() as session:
        row = await session.get(AppOption, PROXY_KEY)
    if row is not None and isinstance(row.value.get("enabled"), bool):
        _use_proxy = row.value["enabled"]


async def set_proxy(enabled: bool) -> None:
    global _use_proxy
    async with MainSessionLocal() as session:
        row = await session.get(AppOption, PROXY_KEY)
        if row is None:
            row = AppOption(key=PROXY_KEY)
            session.add(row)
        row.value, row.updated_at = {"enabled": enabled}, now_tz()
        await session.commit()
    _use_proxy = enabled
    log_event("app", "info", f"Режим прокси {'включён' if enabled else 'выключен'}", "Gemini и Telegram теперь идут " + ("через Vercel" if enabled else "напрямую"))


def status() -> dict:
    settings = get_settings()
    return {
        "use_proxy": proxy_wanted(),
        "proxy_configured": proxy_configured(),
        "direct_gemini": bool(settings.gemini_api_key),
        "telegram": bool(settings.telegram_bot_token),
        "drive": bool(settings.gdrive_backups_folder_id),
    }
