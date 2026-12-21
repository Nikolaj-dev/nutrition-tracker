import asyncio
import base64
import contextlib

import httpx

from app.api.chat import MAX_IMAGE_BASE64, run_chat
from app.api.router import build_dashboard
from app.core.config import get_settings
from app.core.timeutil import today_in_zone
from app.db.models import ChatMessage, NutritionEntry
from app.db.session import MainSessionLocal
from app.services import gemini, network
from app.services.applog import error_details, log_event

POLL_SECONDS = 25
TIMEOUT = httpx.Timeout(POLL_SECONDS + 20.0, connect=10.0)
BACKOFF = (5, 15, 60)
IMAGE_MIME = ("image/jpeg", "image/png", "image/webp")
AUDIO_MIME = ("audio/ogg", "audio/mpeg", "audio/mp3", "audio/wav", "audio/x-wav", "audio/aac", "audio/mp4", "audio/flac")
UNDO = "undo:"
COMMANDS = [
    {"command": "today", "description": "Итоги дня"},
    {"command": "help", "description": "Как пользоваться"},
]
HELP = (
    "Пишите, что съели или выпили, надиктуйте голосовым или пришлите фото еды — запишу в AnemoBook, как чат в приложении.\n"
    "Например: «кофе с молоком и 2 кубика сахара», «на обед борщ 300 г и хлеб».\n"
    "Время можно указать в тексте: «в 8:30 овсянка».\n\n"
    "/today — итоги дня\n"
    "Под каждым ответом есть кнопка «Отменить» — удалит добавленные записи."
)


class TelegramError(RuntimeError):
    def __init__(self, message: str) -> None:
        token = get_settings().telegram_bot_token
        super().__init__(message.replace(token, "<token>") if token else message)


def allowed_users() -> set[int]:
    return {int(part) for part in get_settings().telegram_allowed_users.replace(";", ",").split(",") if part.strip().isdigit()}


def fmt(value: float) -> str:
    return f"{round(value):,}".replace(",", " ")


def items_text(items: list[dict]) -> str:
    lines = [f"• {item['item_name']}" + (f" — {item['amount_text']}" if item.get("amount_text") else "") + f" · {fmt(item['calories'])} ± {fmt(item['calories_dev'])} HP" for item in items]
    if len(items) > 1:
        lines.append(f"Итого: {fmt(sum(item['calories'] for item in items))} HP")
    return "\n".join(lines)


def day_text(dashboard: dict) -> str:
    targets = dashboard["targets"]
    lines = [
        f"Сегодня: {fmt(dashboard['eaten_calories'])} ± {fmt(dashboard['calories_dev'])} из {fmt(targets['daily_calorie_target'])} HP"
        f" (коридор {fmt(targets['calorie_corridor_min'])}–{fmt(targets['daily_calorie_target'])})",
        f"Б {fmt(dashboard['protein'])}/{fmt(targets['protein_target_g'])} г · Ж {fmt(dashboard['fat'])}/{fmt(targets['fat_target_g'])} г"
        f" · У {fmt(dashboard['carbs'])}/{fmt(targets['carbs_target_g'])} г · клетчатка {fmt(dashboard['fiber'])}/{fmt(targets['fiber_target_g'])} г",
        f"Жидкость: {fmt(dashboard['liquid_ml'])} из {fmt(targets['daily_water_target_ml'])} мл",
    ]
    entries = dashboard["entries"]
    if entries:
        lines.append("")
        lines += [f"{entry['recorded_at'][11:16]} {entry['item_name']} · {fmt(entry['calories'])} HP" for entry in entries]
    return "\n".join(lines)


class TelegramBot:
    def __init__(self, mirror) -> None:
        self.mirror = mirror
        self.task: asyncio.Task | None = None
        self.client: httpx.AsyncClient | None = None
        self.refused: set[int] = set()

    @property
    def enabled(self) -> bool:
        return bool(get_settings().telegram_bot_token)

    def start(self) -> None:
        if self.enabled:
            self.task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self.task is not None:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task

    def _route(self, method: str = "", file: str = "") -> tuple[str, dict[str, str], dict[str, str]]:
        """(url, query, headers): through the Vercel relay in proxy mode, otherwise straight to Telegram."""
        settings = get_settings()
        if network.proxy_wanted():
            if not network.proxy_configured():
                raise TelegramError("включён режим прокси, но GEMINI_PROXY_URL и GEMINI_PROXY_TOKEN не заданы")
            headers = {"x-proxy-token": settings.gemini_proxy_token, "x-telegram-token": settings.telegram_bot_token}
            return f"{network.proxy_base()}/api/telegram", {"method": method} if method else {"file": file}, headers
        token = settings.telegram_bot_token
        url = f"{network.TELEGRAM_API}/bot{token}/{method}" if method else f"{network.TELEGRAM_API}/file/bot{token}/{file}"
        return url, {}, {}

    async def ping(self, timeout: httpx.Timeout) -> str:
        async with httpx.AsyncClient(timeout=timeout) as client:
            me = await self.call("getMe", via=client)
        return f"@{me.get('username', '?')}"

    async def call(self, method: str, via: httpx.AsyncClient | None = None, **payload):
        url, query, headers = self._route(method=method)
        try:
            response = await (via or self.client).post(url, params=query, json=payload, headers=headers)
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise TelegramError(f"{method}: {type(exc).__name__}: {exc}"[:300]) from exc
        if not body.get("ok"):
            raise TelegramError(f"{method}: {response.status_code} {body.get('description') or body.get('error') or ''}"[:300])
        return body.get("result")

    async def download(self, file_id: str) -> bytes:
        info = await self.call("getFile", file_id=file_id)
        try:
            url, query, headers = self._route(file=info["file_path"])
            response = await self.client.get(url, params=query, headers=headers)
            response.raise_for_status()
        except (httpx.HTTPError, KeyError, TypeError) as exc:
            raise TelegramError(f"файл: {type(exc).__name__}: {exc}"[:300]) from exc
        return response.content

    async def say(self, chat_id: int, text: str, undo: int | None = None) -> None:
        markup = {"inline_keyboard": [[{"text": "↩️ Отменить", "callback_data": f"{UNDO}{undo}"}]]} if undo else None
        await self.call("sendMessage", chat_id=chat_id, text=text[:4000], **({"reply_markup": markup} if markup else {}))

    async def _loop(self) -> None:
        offset, failures, ready = 0, 0, False
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            self.client = client
            while True:
                try:
                    if not ready:
                        await self.call("deleteWebhook")
                        await self.call("setMyCommands", commands=COMMANDS)
                        me = await self.call("getMe")
                        ready = True
                        log_event("app", "info", f"Telegram-бот запущен: @{me.get('username', '?')}", "", {"Разрешённые ID": sorted(allowed_users()) or "никто"})
                    updates = await self.call("getUpdates", offset=offset, timeout=POLL_SECONDS, allowed_updates=["message", "callback_query"])
                    failures = 0
                except TelegramError as exc:
                    pause = BACKOFF[min(failures, len(BACKOFF) - 1)]
                    if failures == 0:
                        log_event("app", "warning", "Telegram-бот: нет связи, повторяю", str(exc))
                    failures += 1
                    await asyncio.sleep(pause)
                    continue
                for update in updates or []:
                    offset = max(offset, int(update.get("update_id", 0)) + 1)
                    try:
                        await self.handle(update)
                    except Exception as exc:
                        log_event("app", "error", "Telegram-бот: сбой обработки сообщения", f"{type(exc).__name__}: {exc}"[:300], error_details(exc))

    async def handle(self, update: dict) -> None:
        if "callback_query" in update:
            await self.on_callback(update["callback_query"])
            return
        message = update.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id")
        user_id = (message.get("from") or {}).get("id")
        if chat_id is None or user_id is None:
            return
        if user_id not in allowed_users():
            await self.refuse(chat_id, user_id, message.get("from") or {})
            return
        text = " ".join(str(message.get("text") or message.get("caption") or "").split())[:2000]
        command = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
        if command in ("/start", "/help"):
            await self.say(chat_id, HELP)
            return
        if command == "/today":
            async with MainSessionLocal() as session:
                await self.say(chat_id, day_text(await build_dashboard(session, today_in_zone())))
            return
        image = await self.image_of(chat_id, message)
        if image is False:
            return
        if not text and image is None:
            await self.say(chat_id, "Пришлите текст, фото еды или голосовое сообщение.")
            return
        await self.chat(chat_id, text, image)

    async def refuse(self, chat_id: int, user_id: int, sender: dict) -> None:
        await self.say(chat_id, f"Это личный бот AnemoBook. Ваш Telegram ID: {user_id}. Чтобы пользоваться, добавьте его в TELEGRAM_ALLOWED_USERS на сервере.")
        if user_id not in self.refused:
            self.refused.add(user_id)
            log_event("app", "warning", "Telegram-бот: сообщение от постороннего", f"ID {user_id}", {"Имя": sender.get("username") or sender.get("first_name") or "—"})

    async def image_of(self, chat_id: int, message: dict) -> gemini.ChatImage | None | bool:
        """The attached photo as base64; False when it was attached but cannot be used (the user has been told)."""
        voice = message.get("voice") or (message.get("audio") if str((message.get("audio") or {}).get("mime_type", "")) in AUDIO_MIME else None)
        if message.get("photo"):
            file_id, mime_type = message["photo"][-1]["file_id"], "image/jpeg"
        elif str((message.get("document") or {}).get("mime_type", "")) in IMAGE_MIME:
            file_id, mime_type = message["document"]["file_id"], message["document"]["mime_type"]
        elif voice:
            file_id, mime_type = voice["file_id"], str(voice.get("mime_type") or "audio/ogg")
        else:
            return None
        await self.call("sendChatAction", chat_id=chat_id, action="typing")
        data = base64.b64encode(await self.download(file_id)).decode("ascii")
        if len(data) > MAX_IMAGE_BASE64:
            await self.say(chat_id, "Голосовое слишком длинное — запишите короче." if voice else "Фото слишком большое — пришлите его как фото, а не файлом.")
            return False
        return gemini.ChatImage(mime_type, data)

    async def chat(self, chat_id: int, text: str, image: gemini.ChatImage | None) -> None:
        await self.call("sendChatAction", chat_id=chat_id, action="typing")
        day = today_in_zone()
        try:
            async with MainSessionLocal() as session:
                _, bot = await run_chat(session, text, image, day)
        except gemini.GeminiError as exc:
            await self.say(chat_id, f"Gemini не ответил: {exc}\nПопробуйте ещё раз через минуту.")
            return
        if not bot.items:
            await self.say(chat_id, bot.text)
            return
        await self.mirror.push_dates([day])
        await self.say(chat_id, f"{bot.text}\n\n{items_text(bot.items)}", undo=bot.id)

    async def on_callback(self, query: dict) -> None:
        user_id = (query.get("from") or {}).get("id")
        data = str(query.get("data") or "")
        message = query.get("message") or {}
        if user_id not in allowed_users() or not data.startswith(UNDO) or not data[len(UNDO):].isdigit():
            await self.call("answerCallbackQuery", callback_query_id=query["id"])
            return
        removed, days = 0, set()
        async with MainSessionLocal() as session:
            reply = await session.get(ChatMessage, int(data[len(UNDO):]))
            for item in (reply.items if reply else None) or []:
                entry = await session.get(NutritionEntry, item.get("id"))
                if entry is not None:
                    days.add(entry.consumed_date)
                    await session.delete(entry)
                    removed += 1
            await session.commit()
        if days:
            await self.mirror.push_dates(sorted(days))
        await self.call("answerCallbackQuery", callback_query_id=query["id"], text=f"Удалено записей: {removed}" if removed else "Записи уже удалены")
        chat_id = (message.get("chat") or {}).get("id")
        if chat_id is not None and message.get("message_id"):
            await self.call("editMessageText", chat_id=chat_id, message_id=message["message_id"], text=f"{message.get('text', '')}\n\n↩️ Отменено")
