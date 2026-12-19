import json
from dataclasses import dataclass
from datetime import date, datetime

import httpx
from pydantic import ValidationError

from app.core.config import get_settings
from app.core.timeutil import iso_seconds
from app.schemas.nutrition import EntryCreate

TIMEOUT = httpx.Timeout(60.0, connect=10.0)
HISTORY_LIMIT = 12
GOOGLE_API = "https://generativelanguage.googleapis.com/"

ENTRY_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "entry_type": {"type": "STRING", "enum": ["food", "drink"]},
        "item_name": {"type": "STRING"},
        "amount_text": {"type": "STRING"},
        "time": {"type": "STRING", "description": "HH:MM, если пользователь указал время приёма; иначе пустая строка"},
        "grams_est": {"type": "NUMBER"},
        "calories": {"type": "NUMBER"},
        "calories_dev": {"type": "NUMBER"},
        "protein": {"type": "NUMBER"},
        "fat": {"type": "NUMBER"},
        "carbs": {"type": "NUMBER"},
        "fiber": {"type": "NUMBER"},
    },
    "required": ["entry_type", "item_name", "amount_text", "time", "grams_est", "calories", "calories_dev", "protein", "fat", "carbs", "fiber"],
}
RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {"reply": {"type": "STRING"}, "entries": {"type": "ARRAY", "items": ENTRY_SCHEMA}},
    "required": ["reply", "entries"],
}

INSTRUCTION = """Ты — ассистент дневника питания «Хроники выживания». Пользователь пишет по-русски, что съел или выпил, иногда присылает фото.

Задача: оценить каждую позицию и вернуть JSON по схеме.
- entries — только НОВЫЕ позиции из последнего сообщения пользователя. Прошлые сообщения — контекст, их не повторяй. Цифры из прошлых ответов не копируй — каждый раз считай заново.
- Сложное блюдо можно записать одной позицией, но напиток с добавками раздели: «Кофе с молоком, 2 сахара» → кофе, молоко, сахар.
- entry_type: "drink" для напитков (вода, чай, кофе, молоко, кефир, сок), иначе "food". Супы — "food".
- grams_est: оценка веса в граммах, для напитков — объём в мл.
- calories в ккал. Считай от калорийности на 100 г готового продукта по справочникам (USDA, Скурихин): calories = ккал/100 г × grams_est / 100. Если вид приготовления не назван, бери самый обычный (грудка — отварная/жареная без панировки, гречка — отварная). Не занижай.
- Белки, жиры, углеводы должны сходиться с калориями: 4×Б + 9×Ж + 4×У ≈ calories.
- calories_dev — честная погрешность оценки в ккал (по фото больше, по точным граммам меньше).
- protein, fat, carbs, fiber — граммы, числа с точностью до 0.1.
- amount_text — коротко, как в меню: "~250 г", "1 кружка 300 мл", "2 шт".
- time — "HH:MM", только если пользователь явно назвал время; иначе "".
- Если в сообщении нет еды (вопрос, приветствие, просьба совета) — entries пустой, а в reply ответь по делу, кратко.
- reply — одна-две фразы по-русски: что записано и сколько HP суммарно (HP = ккал). Без markdown."""


class GeminiError(RuntimeError):
    pass


@dataclass
class ChatImage:
    mime_type: str
    data_base64: str


@dataclass
class Analysis:
    reply: str
    entries: list[EntryCreate]


def configured() -> bool:
    settings = get_settings()
    return bool(settings.gemini_proxy_url and settings.gemini_proxy_token) or bool(settings.gemini_api_key)


def endpoint() -> tuple[str, dict[str, str]]:
    settings = get_settings()
    path = f"v1beta/models/{settings.gemini_model}:generateContent"
    if settings.gemini_proxy_url and settings.gemini_proxy_token:
        url = f"{settings.gemini_proxy_url.rstrip('/')}/api/proxy"
        return f"{url}?path={path}", {"x-proxy-token": settings.gemini_proxy_token}
    return GOOGLE_API + path, {"x-goog-api-key": settings.gemini_api_key}


def context_note(day: date, now: datetime, targets: dict, eaten: dict) -> str:
    return (
        f"Сейчас {iso_seconds(now)} (Asia/Qyzylorda). Записи пойдут в день {day.isoformat()}. "
        f"Нормы: HP {targets['calorie_corridor_min']}–{targets['daily_calorie_target']}, белки {targets['protein_target_g']} г, "
        f"жиры {targets['fat_target_g']} г, углеводы {targets['carbs_target_g']} г, клетчатка {targets['fiber_target_g']} г. "
        f"Уже съедено за день: {round(eaten['calories'])} HP, Б {round(eaten['protein'])}, Ж {round(eaten['fat'])}, У {round(eaten['carbs'])}."
    )


def build_request(text: str, image: ChatImage | None, history: list[tuple[str, str]], note: str) -> dict:
    contents = [{"role": "model" if role == "bot" else "user", "parts": [{"text": message}]} for role, message in history[-HISTORY_LIMIT:] if message]
    parts: list[dict] = [{"text": f"[{note}]\n{text or 'Что на фото? Запиши.'}"}]
    if image is not None:
        parts.append({"inline_data": {"mime_type": image.mime_type, "data": image.data_base64}})
    contents.append({"role": "user", "parts": parts})
    return {
        "system_instruction": {"parts": [{"text": INSTRUCTION}]},
        "contents": contents,
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": RESPONSE_SCHEMA, "temperature": 0.2},
    }


def parse_response(body: dict, day: date, fallback_time: datetime) -> Analysis:
    try:
        text = "".join(part.get("text", "") for part in body["candidates"][0]["content"]["parts"] if not part.get("thought"))
        data = json.loads(text)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        reason = body.get("promptFeedback", {}).get("blockReason") if isinstance(body, dict) else None
        raise GeminiError(f"Gemini вернул некорректный ответ{f' ({reason})' if reason else ''}") from exc
    entries: list[EntryCreate] = []
    for item in data.get("entries") or []:
        recorded = fallback_time
        time = str(item.get("time") or "")
        if len(time) == 5 and time[2] == ":" and time.replace(":", "").isdigit():
            recorded = fallback_time.replace(hour=int(time[:2]) % 24, minute=int(time[3:]) % 60, second=0)
        try:
            entries.append(
                EntryCreate(
                    recorded_at=recorded,
                    consumed_date=day,
                    entry_type=item.get("entry_type", "food"),
                    item_name=str(item.get("item_name") or "Блюдо")[:300],
                    amount_text=str(item.get("amount_text") or "")[:200],
                    **{key: max(0.0, float(item.get(key) or 0)) for key in ("grams_est", "calories", "calories_dev", "protein", "fat", "carbs", "fiber")},
                )
            )
        except (ValidationError, TypeError, ValueError) as exc:
            raise GeminiError(f"Gemini вернул запись, не прошедшую проверку: {exc}") from exc
    reply = str(data.get("reply") or "").strip() or ("Записано." if entries else "Не нашёл еды в сообщении.")
    return Analysis(reply, entries)


async def analyze(text: str, image: ChatImage | None, history: list[tuple[str, str]], note: str, day: date, fallback_time: datetime) -> Analysis:
    if not configured():
        raise GeminiError("Gemini не настроен: задайте GEMINI_PROXY_URL и GEMINI_PROXY_TOKEN (или GEMINI_API_KEY)")
    url, headers = endpoint()
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(url, json=build_request(text, image, history, note), headers=headers)
    except httpx.HTTPError as exc:
        raise GeminiError(f"Нет связи с Gemini: {exc.__class__.__name__}") from exc
    if response.status_code != 200:
        try:
            message = response.json().get("error", {}).get("message") or response.text
        except ValueError:
            message = response.text
        raise GeminiError(f"Gemini ответил {response.status_code}: {str(message)[:300]}")
    return parse_response(response.json(), day, fallback_time)
