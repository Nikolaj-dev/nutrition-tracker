"""Очередь моделей и ключей Gemini: при лимите или сбое запрос уходит на следующую пару."""

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from app.core.config import get_settings
from app.core.timeutil import as_zone
from app.services import network

# Free-tier daily quotas reset at midnight Pacific time.
QUOTA_ZONE = ZoneInfo("America/Los_Angeles")
MINUTE_PAUSE = 60
BUSY_PAUSE = 30
GONE_PAUSE = 24 * 3600
SWITCH_STATUSES = (404, 429, 500, 503, 504)
# The proxy answers 501 when the requested key slot has no key on Vercel.
MISSING_SLOT = 501


@dataclass
class Pause:
    """До какого времени пару модель+ключ нельзя трогать и почему."""

    until: float
    status: int
    reason: str


@dataclass(frozen=True)
class Route:
    """Одна попытка: модель и номер ключа."""

    model: str
    slot: int

    @property
    def key(self) -> str:
        """Ключ паузы этой пары модель+ключ."""
        return f"{self.model}#{self.slot}"

    def label(self) -> str:
        """Подпись для журнала и настроек. Номер ключа добавляется, только если ключей несколько."""
        return self.model if len(slots()) == 1 else f"{self.model} (ключ {self.slot})"


_paused: dict[str, Pause] = {}
_last_ok: dict[str, Route] = {}


def chain(task: str) -> list[str]:
    """Список моделей задачи: smart для чата, фото и голоса, light для иконок и коротких фраз."""
    settings = get_settings()
    raw = settings.gemini_models_smart if task == "smart" else settings.gemini_models_light
    models = [name.strip() for name in raw.split(",") if name.strip()]
    return list(dict.fromkeys(models)) or ["gemini-3.5-flash-lite"]


def direct_keys() -> list[str]:
    """Ключи для прямого доступа, без пустых."""
    settings = get_settings()
    return [key for key in (settings.gemini_api_key, settings.gemini_api_key_2) if key]


def slots() -> list[int]:
    """Номера ключей с единицы. У каждого ключа своя бесплатная квота."""
    if network.use_proxy():
        return list(range(1, max(1, get_settings().gemini_proxy_keys) + 1))
    return list(range(1, len(direct_keys()) + 1)) or [1]


def until_quota_reset() -> float:
    """Сколько секунд до сброса дневной квоты. Квота Gemini обновляется в полночь по тихоокеанскому времени."""
    now = datetime.now(QUOTA_ZONE)
    reset = (now + timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
    return (reset - now).total_seconds()


def pause_seconds(response: httpx.Response) -> tuple[float, str]:
    """На сколько отложить эту пару и как назвать причину: лимит, перегрузка или недоступная модель."""
    status = response.status_code
    if status == MISSING_SLOT:
        return GONE_PAUSE, "ключ не задан на прокси"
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


def pause(route: Route, response: httpx.Response) -> Pause:
    """Ставит пару на паузу после неудачного ответа, чтобы следующий запрос её не трогал."""
    seconds, reason = pause_seconds(response)
    _paused[route.key] = Pause(time.time() + seconds, response.status_code, reason)
    return _paused[route.key]


def order(task: str) -> list[Route]:
    """Какие пары модель+ключ пробовать. Сначала лучшая модель на всех ключах. Если все на паузе, берётся та, что освободится раньше."""
    now = time.time()
    routes = [Route(model, slot) for model in chain(task) for slot in slots()]
    free = [route for route in routes if route.key not in _paused or _paused[route.key].until <= now]
    if free:
        return free
    return [min(routes, key=lambda route: _paused[route.key].until)]


def mark_ok(task: str, route: Route) -> None:
    """Снимает паузу после удачного ответа и запоминает, чем пользовались в прошлый раз."""
    _paused.pop(route.key, None)
    _last_ok[task] = route


def paused_until(route: Route) -> str:
    """Время окончания паузы для сообщения в журнале."""
    return as_zone(datetime.fromtimestamp(_paused[route.key].until).astimezone()).strftime("%H:%M")


def status() -> dict:
    """Состояние цепочки для экрана логов: модели, ключи и что сейчас на паузе."""
    now = time.time()
    return {
        "smart": chain("smart"),
        "light": chain("light"),
        "keys": len(slots()),
        "last_used": {task: route.label() for task, route in _last_ok.items()},
        "paused": [
            {"model": key.replace("#", " (ключ ") + ")" if len(slots()) > 1 else key.split("#")[0], "reason": state.reason, "status": state.status,
             "until": as_zone(datetime.fromtimestamp(state.until).astimezone()).strftime("%H:%M")}
            for key, state in _paused.items()
            if state.until > now
        ],
    }


def summary() -> str:
    """Короткая строка о моделях и паузах для сводки журнала Gemini."""
    state = status()
    smart = state["last_used"].get("smart") or order("smart")[0].label()
    light = state["last_used"].get("light") or order("light")[0].label()
    text = f"ключей: {state['keys']}; чат: {smart}, фоновые задачи: {light}"
    if state["paused"]:
        text += "; на паузе: " + ", ".join(f"{item['model']} ({item['reason']} до {item['until']})" for item in state["paused"])
    return text
