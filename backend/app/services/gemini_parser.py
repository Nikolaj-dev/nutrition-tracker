import json
import time
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import get_settings
from app.core.timeutil import ZONE, as_zone, iso_seconds, now_tz, num
from app.schemas.nutrition import InboxEntry
from app.services.ids import ENTRY_ID_RE, entry_id_base

DEFAULT_MODEL = "gemini-3.5-flash-lite"
MAX_MEALS = 30
AUDIO_TYPES = {"audio/webm", "audio/mp4", "audio/ogg", "audio/wav", "audio/mpeg", "audio/x-m4a"}

SYSTEM_INSTRUCTION = (
    "Ты ведёшь личный дневник питания и разбираешь описание на отдельные позиции. "
    "Каждый продукт или напиток — отдельная запись, добавки не смешивай с основой. "
    "Кофе или чай с молоком и сахаром — это три позиции: основа, молоко и сахар. "
    "Оценивай вес или объём и КБЖУ именно этой порции. Для напитков grams_est — миллилитры. "
    "entry_type равен drink для любой жидкости, включая кофе, чай, молоко и воду, и food для твёрдой еды и сахара. "
    "id имеет вид YYYY-MM-DD_HH-MM-SS_N, N начинается с 1 внутри одной секунды. "
    "recorded_at — дата и время ISO 8601 с суффиксом +05:00, часовой пояс Asia/Qyzylorda. "
    "Если человек не назвал время, бери текущее время из запроса. "
    "photo всегда пустая строка. Названия пиши по-русски, как в описании."
)


class GeminiNotConfigured(RuntimeError):
    pass


class GeminiParseError(RuntimeError):
    pass


class ParsedMeal(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = ""
    recorded_at: str = ""
    entry_type: str = "food"
    item_name: str = ""
    amount_text: str = ""
    grams_est: float = 0
    calories: float = 0
    protein: float = 0
    fat: float = 0
    carbs: float = 0
    photo: str = ""


class FoodText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)


class MealBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[dict] = Field(min_length=1, max_length=30)


def audio_mime(content_type: str) -> str:
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    return mime if mime in AUDIO_TYPES else "audio/webm"


def transcribe_audio(data: bytes, content_type: str) -> str:
    if len(data) < 200:
        raise ValueError("Запись слишком короткая")
    client, types, model = _gemini_client()
    prompt = (
        "Дословно расшифруй русскую речь из этой записи. "
        "Верни только сказанный текст, без кавычек и пояснений. "
        "Если речи нет, верни пустую строку."
    )
    response = _generate(
        client,
        model=model,
        contents=[types.Part.from_bytes(data=data, mime_type=audio_mime(content_type)), prompt],
        config=types.GenerateContentConfig(temperature=0),
    )
    return str(getattr(response, "text", "") or "").strip().strip('"')


def parse_food_text(text: str) -> list[dict]:
    cleaned = " ".join(text.split())
    if not cleaned:
        raise ValueError("Введите, что вы съели")
    client, types, model = _gemini_client()
    moment = iso_seconds(now_tz())
    prompt = f"Сейчас {moment}, часовой пояс Asia/Qyzylorda (UTC+5).\n\n{cleaned}"
    response = _generate(
        client,
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_schema=list[ParsedMeal],
            temperature=0.2,
        ),
    )
    documents = normalize_meals(_parsed_meals(response))
    if not documents:
        raise GeminiParseError("Gemini не вернул ни одной позиции")
    return documents


def normalize_meals(meals: list[ParsedMeal], moment: datetime | None = None) -> list[dict]:
    now = as_zone(moment or now_tz())
    used: set[str] = set()
    documents: list[dict] = []
    for meal in meals:
        name = " ".join(meal.item_name.split())
        if not name:
            continue
        recorded = _recorded(meal.recorded_at, now)
        kind = meal.entry_type if meal.entry_type in {"food", "drink"} else "food"
        document = {
            "id": _unique_id(meal.id, recorded, used),
            "recorded_at": iso_seconds(recorded),
            "entry_type": kind,
            "item_name": name[:300],
            "amount_text": " ".join(meal.amount_text.split())[:200],
            "grams_est": num(_nonneg(meal.grams_est)),
            "calories": num(_nonneg(meal.calories)),
            "protein": num(_nonneg(meal.protein)),
            "fat": num(_nonneg(meal.fat)),
            "carbs": num(_nonneg(meal.carbs)),
            "photo": "",
        }
        InboxEntry.model_validate(document)
        documents.append(document)
        if len(documents) >= MAX_MEALS:
            break
    return documents


def inbox_document(entry: InboxEntry) -> dict:
    recorded = as_zone(entry.recorded_at)
    return {
        "id": entry.id,
        "recorded_at": iso_seconds(recorded),
        "entry_type": entry.entry_type,
        "item_name": entry.item_name,
        "amount_text": entry.amount_text,
        "grams_est": num(entry.grams_est),
        "calories": num(entry.calories),
        "protein": num(entry.protein),
        "fat": num(entry.fat),
        "carbs": num(entry.carbs),
        "photo": "",
    }


def _gemini_client():
    settings = get_settings()
    api_key = settings.gemini_api_key.strip()
    if not api_key:
        raise GeminiNotConfigured("В .env не задан GEMINI_API_KEY")
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise GeminiParseError("Пакет google-genai не установлен") from exc
    model = settings.gemini_model.strip() or DEFAULT_MODEL
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=60_000))
    return client, types, model


def _generate(client, *, model: str, contents, config):
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            return client.models.generate_content(model=model, contents=contents, config=config)
        except Exception as exc:
            last_error = exc
            temporary = any(token in str(exc) for token in ("503", "429", "UNAVAILABLE"))
            if not temporary or attempt == 2:
                raise GeminiParseError(f"Gemini не разобрал текст: {exc}") from exc
            time.sleep(1.5 * (attempt + 1))
    raise GeminiParseError(f"Gemini не разобрал текст: {last_error}")


def _parsed_meals(response: object) -> list[ParsedMeal]:
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, list) and parsed:
        return [_as_meal(item) for item in parsed]
    raw = getattr(response, "text", "") or ""
    if not str(raw).strip():
        raise GeminiParseError("Gemini вернул пустой ответ")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise GeminiParseError("Gemini вернул не JSON") from exc
    if isinstance(data, dict):
        data = data.get("entries") or data.get("meals") or data.get("items")
    if not isinstance(data, list):
        raise GeminiParseError("Gemini вернул не список позиций")
    return [_as_meal(item) for item in data]


def _as_meal(item: object) -> ParsedMeal:
    if isinstance(item, ParsedMeal):
        return item
    if hasattr(item, "model_dump"):
        return ParsedMeal.model_validate(item.model_dump())
    return ParsedMeal.model_validate(item)


def _recorded(value: str, fallback: datetime) -> datetime:
    text = (value or "").strip()
    if not text:
        return fallback
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return fallback
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZONE)
    return as_zone(parsed)


def _unique_id(proposed: str, recorded: datetime, used: set[str]) -> str:
    candidate = (proposed or "").strip()
    if ENTRY_ID_RE.fullmatch(candidate) and candidate not in used:
        used.add(candidate)
        return candidate
    base = entry_id_base(recorded)
    number = 1
    while True:
        candidate = f"{base}_{number}"
        if candidate not in used:
            used.add(candidate)
            return candidate
        number += 1


def _nonneg(value: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0
    if number < 0:
        return 0
    return number
