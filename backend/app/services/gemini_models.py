import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from app.core.config import get_settings
from app.core.timeutil import as_zone

# Free-tier daily quotas reset at midnight Pacific time.
QUOTA_ZONE = ZoneInfo("America/Los_Angeles")
MINUTE_PAUSE = 60
BUSY_PAUSE = 30
GONE_PAUSE = 24 * 3600
SWITCH_STATUSES = (404, 429, 500, 503, 504)


@dataclass
class Pause:
    until: float
    status: int
    reason: str


_paused: dict[str, Pause] = {}
_last_ok: dict[str, str] = {}


def chain(task: str) -> list[str]:
    """task: "smart" (chat, photos, voice) or "light" (icons, short phrases)."""
    settings = get_settings()
    raw = settings.gemini_models_smart if task == "smart" else settings.gemini_models_light
    models = [name.strip() for name in raw.split(",") if name.strip()]
    return list(dict.fromkeys(models)) or ["gemini-3.5-flash-lite"]


def until_quota_reset() -> float:
    now = datetime.now(QUOTA_ZONE)
    reset = (now + timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
    return (reset - now).total_seconds()


def pause_seconds(response: httpx.Response) -> tuple[float, str]:
    status = response.status_code
    if status == 404:
        return GONE_PAUSE, "модель недоступна для ключа"
    if status != 429:
        return BUSY_PAUSE, "перегружена"
    try:
        details = response.json().get("error", {}).get("details") or []
    except (ValueError, AttributeError):
        details = []
    quotas = " ".join(str(violation.get("quotaId", "")) for item in details for violation in item.get("violations") or [])
    if "PerDay" in quotas:
        return until_quota_reset(), "дневной лимит"
    for item in details:
        delay = re.fullmatch(r"(\d+(?:\.\d+)?)s", str(item.get("retryDelay", "")))
        if delay:
            return float(delay.group(1)) + 1, "лимит в минуту"
    return MINUTE_PAUSE, "лимит"


def pause(model: str, response: httpx.Response) -> Pause:
    seconds, reason = pause_seconds(response)
    _paused[model] = Pause(time.time() + seconds, response.status_code, reason)
    return _paused[model]


def order(task: str) -> list[str]:
    """Models free to try, in priority order; when all are paused, the one that frees up first."""
    now = time.time()
    models = chain(task)
    free = [model for model in models if model not in _paused or _paused[model].until <= now]
    if free:
        return free
    return [min(models, key=lambda model: _paused[model].until)]


def mark_ok(task: str, model: str) -> None:
    _paused.pop(model, None)
    _last_ok[task] = model


def paused_until(model: str) -> str:
    return as_zone(datetime.fromtimestamp(_paused[model].until).astimezone()).strftime("%H:%M")


def status() -> dict:
    now = time.time()
    return {
        "smart": chain("smart"),
        "light": chain("light"),
        "last_used": dict(_last_ok),
        "paused": [
            {"model": model, "reason": state.reason, "status": state.status, "until": paused_until(model)}
            for model, state in _paused.items()
            if state.until > now
        ],
    }


def summary() -> str:
    state = status()
    current = state["last_used"].get("smart") or order("smart")[0]
    text = f"чат: {current}, фоновые задачи: {state['last_used'].get('light') or order('light')[0]}"
    if state["paused"]:
        text += "; на паузе: " + ", ".join(f"{item['model']} ({item['reason']} до {item['until']})" for item in state["paused"])
    return text
