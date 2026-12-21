import asyncio
import base64
import json
import time
from dataclasses import dataclass
from datetime import date, datetime

import httpx
from pydantic import ValidationError

from app.core.config import get_settings
from app.core.timeutil import iso_seconds
from app.schemas.nutrition import EntryCreate
from app.services.applog import log_event
from app.services.catalog import name_key

TIMEOUT = httpx.Timeout(60.0, connect=10.0)
HISTORY_LIMIT = 12
# Background jobs (picture search) wait out "high demand" answers instead of giving up for minutes.
BUSY_STATUSES = (429, 503)
BUSY_PAUSES = (5, 15, 40)
REFERENCE_LIMIT = 60
GOOGLE_API = "https://generativelanguage.googleapis.com/"

PER_100 = ("kcal_100g", "protein_100g", "fat_100g", "carbs_100g", "fiber_100g")
MAX_KCAL_100G = 900.0
MAX_MACRO_100G = 100.0
MISMATCH_RATIO = 0.2
MIN_DEV_PCT, MAX_DEV_PCT = 5.0, 60.0

ENTRY_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "entry_type": {"type": "STRING", "enum": ["food", "drink"]},
        "item_name": {"type": "STRING"},
        "amount_text": {"type": "STRING"},
        "time": {"type": "STRING", "description": "HH:MM, если пользователь указал время приёма; иначе пустая строка"},
        "grams_est": {"type": "NUMBER", "description": "вес порции в граммах, для напитков — объём в мл"},
        "kcal_100g": {"type": "NUMBER", "description": "ккал на 100 г продукта в том виде, в каком его съели"},
        "protein_100g": {"type": "NUMBER"},
        "fat_100g": {"type": "NUMBER"},
        "carbs_100g": {"type": "NUMBER"},
        "fiber_100g": {"type": "NUMBER"},
        "water_pct": {"type": "NUMBER", "description": "сколько процентов порции составляет вода, которая увлажняет организм"},
        "uncertainty_pct": {"type": "NUMBER", "description": "погрешность оценки порции и состава, %"},
    },
    "required": ["entry_type", "item_name", "amount_text", "time", "grams_est", *PER_100, "water_pct", "uncertainty_pct"],
}
RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {"reply": {"type": "STRING"}, "entries": {"type": "ARRAY", "items": ENTRY_SCHEMA}},
    "required": ["reply", "entries"],
}

INSTRUCTION = """Ты — ассистент дневника питания AnemoBook. Пользователь пишет по-русски, что съел или выпил, иногда присылает фото.

Задача: разобрать сообщение на позиции и вернуть JSON по схеме. Калории и БЖУ порции приложение посчитает само — от тебя нужны вес порции и состав на 100 г.
- entries — только НОВЫЕ позиции из последнего сообщения пользователя. Прошлые сообщения — контекст, их не повторяй.
- Сложное блюдо можно записать одной позицией, но напиток с добавками раздели: «Кофе с молоком, 2 сахара» → кофе, молоко, сахар.
- item_name — название самого продукта, одно на продукт: именительный падеж, без формы, фасовки, нарезки, количества и того, куда его добавили. «Сахар», а не «Сахар рафинад», «Кубик сахара» или «Сахар в кофе»; «Хлеб серый», а не «Хлеб серый нарезной»; «Молоко 2.5%», а не «Молоко в чай». Форму и количество пиши в amount_text: «2 кубика».
- Отличия, которые меняют состав, в названии оставь: жирность («Молоко 2.5%» и «Молоко 3.2%» — разные), сорт сыра, вид мяса, способ приготовления блюда.
- Если продукт уже есть в каталоге пользователя под другим словом (рафинад = сахар) — бери название из каталога.
- entry_type: "drink" для напитков (вода, чай, кофе, молоко, кефир, сок), иначе "food". Супы — "food".
- grams_est: вес порции в граммах (для напитков — мл). Если вес не назван, оцени по типичной порции или по фото: 1 яйцо ≈ 55 г, кусочек сахара ≈ 5 г, чайная ложка ≈ 5 г, столовая ≈ 15 г.
- kcal_100g, protein_100g, fat_100g, carbs_100g, fiber_100g — состав на 100 г продукта по справочникам (USDA, Скурихин) именно в готовом виде: отварная гречка, а не сухая крупа. Если способ приготовления не назван, бери самый обычный.
- Состав на 100 г должен сходиться: 4×Б + 9×Ж + 4×У ≈ kcal_100g.
- water_pct — доля воды в порции по справочникам, она идёт в дневную гидратацию: вода 100, чай и чёрный кофе 99, газировка 89–90, молоко 87–89, кефир 88–89, сок 85–88, пиво 92 (алкоголь не учитывай), суп и бульон 85–95, арбуз и огурец 92–95. Для крепкого алкоголя (вино, водка, коньяк) и для остальной еды — 0.
- Если продукт есть в личном справочнике пользователя — используй точно такое же название и его состав.
- uncertainty_pct — честная погрешность в процентах: точный вес и простой продукт — 5–10, оценка порции на глаз — 15–30, сложное блюдо по фото — 30–50.
- amount_text — коротко, как в меню: "~250 г", "1 кружка 300 мл", "2 шт".
- time — "HH:MM", только если пользователь явно назвал время; иначе "".
- Если в сообщении нет еды (вопрос, приветствие, просьба совета) — entries пустой, а в reply ответь по делу, кратко.
- reply — одна короткая фраза по-русски о том, что записано. Цифры калорий для записанного НЕ пиши — их покажет приложение. Без markdown."""


class GeminiError(RuntimeError):
    pass


@dataclass
class ChatImage:
    mime_type: str
    data_base64: str


@dataclass
class Reference:
    """A user-saved preset: trusted per-gram values that override Gemini's guess."""

    name: str
    grams: float
    calories: float
    calories_dev: float
    protein: float
    fat: float
    carbs: float
    fiber: float
    water_ml: float | None = None


@dataclass
class Analysis:
    reply: str
    entries: list[EntryCreate]
    sources: list[str]


def catalog_note(names: list[str]) -> str:
    if not names:
        return ""
    return "Каталог продуктов пользователя (если позиция — один из них, item_name пиши в точности так): " + "; ".join(names)


def reference_note(references: list[Reference]) -> str:
    if not references:
        return ""
    lines = [
        f"{ref.name}: {round(ref.calories / ref.grams * 100)} ккал, Б {ref.protein / ref.grams * 100:.1f}, "
        f"Ж {ref.fat / ref.grams * 100:.1f}, У {ref.carbs / ref.grams * 100:.1f} на 100 г"
        for ref in references[:REFERENCE_LIMIT]
    ]
    return "Личный справочник пользователя:\n" + "\n".join(lines)


def number(item: dict, key: str, limit: float) -> float:
    try:
        value = float(item.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0
    return min(max(value, 0.0), limit)


def portion(item: dict, grams: float, reference: Reference | None) -> tuple[dict, str]:
    """Turns per-100 g values into portion totals; the arithmetic is ours, not the model's."""
    if reference is not None:
        scale = grams / reference.grams
        values = {key: getattr(reference, key) * scale for key in ("calories", "calories_dev", "protein", "fat", "carbs", "fiber")}
        return {key: round(value, 1) for key, value in values.items()}, "preset"
    kcal = number(item, "kcal_100g", MAX_KCAL_100G)
    protein, fat, carbs, fiber = (number(item, key, MAX_MACRO_100G) for key in PER_100[1:])
    atwater = 4 * protein + 9 * fat + 4 * carbs + 2 * fiber
    spread, source = 0.0, "estimate"
    if kcal == 0 and atwater > 0:
        kcal, source = atwater, "adjusted"
    elif atwater > 0 and abs(kcal - atwater) > MISMATCH_RATIO * max(kcal, atwater):
        spread, kcal, source = abs(kcal - atwater) / 2, (kcal + atwater) / 2, "adjusted"
    dev_pct = min(max(number(item, "uncertainty_pct", 100), MIN_DEV_PCT), MAX_DEV_PCT)
    factor = grams / 100
    calories = kcal * factor
    totals = {
        "calories": calories,
        "calories_dev": calories * dev_pct / 100 + spread * factor,
        "protein": protein * factor,
        "fat": fat * factor,
        "carbs": carbs * factor,
        "fiber": fiber * factor,
    }
    return {key: round(value, 1) for key, value in totals.items()}, source


def configured() -> bool:
    settings = get_settings()
    return bool(settings.gemini_proxy_url and settings.gemini_proxy_token) or bool(settings.gemini_api_key)


def endpoint(operation: str = "generateContent") -> tuple[str, dict[str, str]]:
    settings = get_settings()
    path = f"v1beta/models/{settings.gemini_model}:{operation}"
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
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": RESPONSE_SCHEMA, "temperature": 0},
    }


def parse_response(body: dict, day: date, fallback_time: datetime, references: list[Reference] | None = None) -> Analysis:
    try:
        text = "".join(part.get("text", "") for part in body["candidates"][0]["content"]["parts"] if not part.get("thought"))
        data = json.loads(text)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        reason = body.get("promptFeedback", {}).get("blockReason") if isinstance(body, dict) else None
        raise GeminiError(f"Gemini вернул некорректный ответ{f' ({reason})' if reason else ''}") from exc
    known = {name_key(ref.name): ref for ref in references or [] if ref.grams > 0}
    entries: list[EntryCreate] = []
    sources: list[str] = []
    for item in data.get("entries") or []:
        recorded = fallback_time
        clock = str(item.get("time") or "")
        if len(clock) == 5 and clock[2] == ":" and clock.replace(":", "").isdigit():
            recorded = fallback_time.replace(hour=int(clock[:2]) % 24, minute=int(clock[3:]) % 60, second=0)
        name = str(item.get("item_name") or "Блюдо")[:300]
        grams = number(item, "grams_est", 100000)
        reference = known.get(name_key(name))
        totals, source = portion(item, grams, reference)
        if reference is not None and reference.water_ml is not None:
            totals["water_ml"] = round(reference.water_ml * grams / reference.grams, 1)
        else:
            totals["water_ml"] = round(grams * number(item, "water_pct", 100) / 100, 1)
        try:
            entries.append(
                EntryCreate(
                    recorded_at=recorded,
                    consumed_date=day,
                    entry_type=item.get("entry_type", "food"),
                    item_name=reference.name if reference else name,
                    amount_text=str(item.get("amount_text") or "")[:200],
                    grams_est=round(grams, 1),
                    **totals,
                )
            )
        except (ValidationError, TypeError, ValueError) as exc:
            raise GeminiError(f"Gemini вернул запись, не прошедшую проверку: {exc}") from exc
        sources.append(source)
    reply = str(data.get("reply") or "").strip() or ("Записано." if entries else "Не нашёл еды в сообщении.")
    return Analysis(reply, entries, sources)


async def analyze(
    text: str,
    image: ChatImage | None,
    history: list[tuple[str, str]],
    note: str,
    day: date,
    fallback_time: datetime,
    references: list[Reference] | None = None,
    catalog: list[str] | None = None,
) -> Analysis:
    if not configured():
        log_event("gemini", "error", "Gemini не настроен", "Задайте GEMINI_PROXY_URL и GEMINI_PROXY_TOKEN на сервере")
        raise GeminiError("Gemini не настроен: задайте GEMINI_PROXY_URL и GEMINI_PROXY_TOKEN (или GEMINI_API_KEY)")
    url, headers = endpoint()
    request = build_request(text, image, history, "\n".join(filter(None, [note, catalog_note(catalog or []), reference_note(references or [])])))
    asked = {
        "Сообщение": text or "(только фото)",
        "Фото": "да" if image else "нет",
        "Реплик в истории": len(history[-HISTORY_LIMIT:]),
        "Продуктов в каталоге": len(catalog or []),
        "Пресетов в справочнике": len(references or []),
        "Модель": get_settings().gemini_model,
    }
    response, elapsed = await post(url, headers, request, "generateContent", asked)
    if response.status_code != 200:
        message = upstream_error(response)
        log_event("gemini", "warning" if response.status_code == 429 else "error", f"Gemini ответил {response.status_code}", message, asked, elapsed)
        raise GeminiError(f"Gemini ответил {response.status_code}: {message}")
    body = response.json()
    try:
        analysis = parse_response(body, day, fallback_time, references)
    except GeminiError as exc:
        log_event("gemini", "error", "Некорректный ответ модели", str(exc), {**asked, "Сырой ответ": json.dumps(body, ensure_ascii=False)[:2000]}, elapsed)
        raise
    usage = body.get("usageMetadata") or {}
    candidate = (body.get("candidates") or [{}])[0]
    count = len(analysis.entries)
    log_event(
        "gemini",
        "info",
        f"Записано позиций: {count}" if count else "Ответ без записей",
        analysis.reply,
        {
            **asked,
            "Записи": [
                f"{entry.item_name} — {entry.grams_est:g} г, {entry.calories:g} ± {entry.calories_dev:g} ккал{SOURCE_NOTE.get(source, '')}"
                for entry, source in zip(analysis.entries, analysis.sources)
            ],
            "Токены: запрос / ответ": f"{usage.get('promptTokenCount', 0)} / {usage.get('candidatesTokenCount', 0)}",
            "Завершение": candidate.get("finishReason", "—"),
            "Версия модели": body.get("modelVersion", "—"),
            "_tokens": int(usage.get("totalTokenCount") or 0),
        },
        elapsed,
    )
    return analysis


SOURCE_NOTE = {"preset": " (из пресета)", "adjusted": " (сверено с БЖУ)"}
PROXY_STATUS = {
    200: "OK",
    400: "запрос отклонён",
    401: "неверный токен прокси",
    403: "доступ запрещён",
    404: "модель или путь не найдены",
    405: "метод не разрешён",
    429: "лимит Gemini исчерпан",
    500: "ошибка на стороне прокси или Gemini",
    502: "прокси не достучался до Gemini",
    503: "Gemini перегружен",
    504: "таймаут",
}


def upstream_error(response: httpx.Response) -> str:
    try:
        body = response.json()
        message = body.get("error", {}).get("message") if isinstance(body.get("error"), dict) else body.get("error")
    except ValueError:
        message = None
    return str(message or response.text or response.reason_phrase)[:300]


async def post(url: str, headers: dict[str, str], payload: dict, operation: str, context: dict) -> tuple[httpx.Response, float]:
    """Sends one request and writes the transport-level record to the proxy log."""
    via_proxy = "x-proxy-token" in headers
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(url, content=body, headers={**headers, "Content-Type": "application/json"})
    except httpx.HTTPError as exc:
        elapsed = (time.perf_counter() - started) * 1000
        target = "прокси" if via_proxy else "Gemini"
        message = f"Нет связи с {target}: {exc.__class__.__name__} {exc}".strip()[:300]
        if via_proxy:
            log_event("proxy", "error", f"{operation}: нет связи", message, {"Адрес": url.split("?")[0], "Отправлено, КБ": round(len(body) / 1024, 1)}, elapsed)
        log_event("gemini", "error", "Запрос не выполнен", message, context, elapsed)
        raise GeminiError(message) from exc
    elapsed = (time.perf_counter() - started) * 1000
    if via_proxy:
        log_proxy(response, elapsed, operation, len(body))
    return response, elapsed


def log_proxy(response: httpx.Response, elapsed: float, operation: str, sent: int) -> None:
    status = response.status_code
    upstream = response.headers.get("x-proxy-upstream-ms")
    vercel_id = response.headers.get("x-vercel-id", "")
    region = response.headers.get("x-proxy-region") or (vercel_id.split("::")[-2] if vercel_id.count("::") >= 2 else "")
    details = {
        "Статус": f"{status} — {PROXY_STATUS.get(status, response.reason_phrase)}",
        "Всего, мс": round(elapsed),
        "Регион функции": region or "—",
        "Отправлено, КБ": round(sent / 1024, 1),
        "Получено, КБ": round(len(response.content) / 1024, 1),
        "Vercel ID": vercel_id or "—",
    }
    if upstream and upstream.isdigit():
        details["Из них Gemini, мс"] = int(upstream)
        details["Прокси и сеть, мс"] = max(0, round(elapsed) - int(upstream))
    title = f"{operation} → {status} {PROXY_STATUS.get(status, '')}".strip()
    level = "info"
    if status != 200:
        details["Ответ"] = upstream_error(response)
        if reached_gemini(response):
            details["Чья ошибка"] = "Gemini (прокси доставил запрос)"
            title = f"{operation} → доставлено, Gemini ответил {status}"
            level = "warning" if status == 429 or status >= 500 else "info"
        else:
            details["Чья ошибка"] = "прокси"
            level = "error"
    log_event("proxy", level, title, "", details, elapsed)


def reached_gemini(response: httpx.Response) -> bool:
    if response.status_code == 502:
        return False
    try:
        return isinstance(response.json().get("error"), dict)
    except (ValueError, AttributeError):
        return False


async def check_connection() -> dict:
    """A cheap countTokens round trip that exercises the whole chain without spending generation quota."""
    if not configured():
        return {"ok": False, "message": "Gemini не настроен на сервере"}
    url, headers = endpoint("countTokens")
    payload = {"contents": [{"role": "user", "parts": [{"text": "проверка связи"}]}]}
    try:
        response, elapsed = await post(url, headers, payload, "Проверка связи", {"Операция": "countTokens"})
    except GeminiError as exc:
        return {"ok": False, "message": str(exc)}
    ok = response.status_code == 200
    message = f"Цепочка работает, {round(elapsed)} мс" if ok else f"{response.status_code}: {upstream_error(response)}"
    if not ok:
        log_event("gemini", "error", f"Проверка связи: {response.status_code}", upstream_error(response), {"Операция": "countTokens"}, elapsed)
    return {"ok": ok, "status": response.status_code, "elapsed_ms": round(elapsed), "message": message}


PLAN_INSTRUCTION = """Для каждого продукта или блюда из списка:
1. icon — одна мультяшная иконка из допустимых, которая лучше всего его изображает (запасной вариант).
Примеры: «Кофе» → hot-beverage, «Чай» → teacup-without-handle, «Молоко 2.5%» → glass-of-milk, «Кефир» → glass-of-milk, «Сок» → beverage-box, «Вода» → cup-with-straw, «Гречка» → cooked-rice, «Курица» → poultry-leg, «Говядина» → cut-of-meat, «Сыр» → cheese-wedge, «Хлеб серый» → bread, «Борщ» → pot-of-food, «Колбаса» → hot-dog, «Творог» → bowl-with-spoon, «Шоколад» → chocolate-bar, «Сахар» → candy, «Мёд» → honey-pot, «Масло сливочное» → butter, «Соль» → salt.
Если точной иконки нет — бери ближайшую по смыслу.
2. queries — 1–2 поисковых запроса на английском (1–2 слова, без слов cartoon/illustration/vector) для поиска нарисованной картинки этого продукта в фотобанке: сначала точный, потом более общий.
Примеры: «Борщ» → ["borscht", "soup"], «Гречка» → ["buckwheat", "porridge"], «Сырники» → ["cheese pancakes", "pancakes"], «Кофе с молоком» → ["latte", "coffee cup"], «Сахар» → ["sugar cubes", "sugar"], «Творог» → ["cottage cheese", "curd"].
name повторяй в точности как во входном списке."""

CHOOSE_INSTRUCTION = """Тебе дают продукты, и к каждому — пронумерованные превью картинок из фотобанка.
Для каждого продукта выбери номер картинки, которая лучше всего изображает именно этот продукт или блюдо целиком: нарисованная (2D, мультяшная, клипарт), продукт крупно и узнаваемо, без людей, текста и посторонних сюжетов.
Если ни одна не подходит — choice = 0. name повторяй в точности как во входных данных."""


@dataclass
class ImagePlan:
    icon: str
    queries: list[str]


async def _generate(system: str, parts: list[dict], schema: dict, context: dict, title: str) -> tuple[list, dict, float]:
    url, headers = endpoint()
    request = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema, "temperature": 0},
    }
    for pause in (*BUSY_PAUSES, 0):
        response, elapsed = await post(url, headers, request, "generateContent", context)
        if response.status_code not in BUSY_STATUSES or not pause:
            break
        await asyncio.sleep(pause)
    if response.status_code != 200:
        message = upstream_error(response)
        log_event("gemini", "error", f"{title}: Gemini ответил {response.status_code}", message, context, elapsed)
        raise GeminiError(message)
    body = response.json()
    try:
        text = "".join(part.get("text", "") for part in body["candidates"][0]["content"]["parts"] if not part.get("thought"))
        items = json.loads(text)
        if not isinstance(items, list):
            raise ValueError("ожидался массив")
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        log_event("gemini", "error", f"{title}: некорректный ответ", str(exc)[:300], context, elapsed)
        raise GeminiError(f"{title}: Gemini вернул некорректный ответ") from exc
    return [item for item in items if isinstance(item, dict)], body.get("usageMetadata") or {}, elapsed


def usage_details(usage: dict) -> dict:
    return {
        "Токены: запрос / ответ": f"{usage.get('promptTokenCount', 0)} / {usage.get('candidatesTokenCount', 0)}",
        "_tokens": int(usage.get("totalTokenCount") or 0),
    }


def parse_plans(items: list[dict], icons: list[str] | tuple[str, ...]) -> dict[str, ImagePlan]:
    plans = {}
    for item in items:
        name, icon = str(item.get("name") or ""), str(item.get("icon") or "")
        queries = [" ".join(str(query).split())[:60] for query in item.get("queries") or [] if str(query).strip()][:2]
        if name and (icon in icons or queries):
            plans[name] = ImagePlan(icon if icon in icons else "", queries)
    return plans


async def plan_images(names: list[str], icons: list[str] | tuple[str, ...]) -> dict[str, ImagePlan]:
    """One request for the whole batch: a fallback icon from the fixed set plus English stock-search queries."""
    if not configured() or not names:
        return {}
    schema = {
        "type": "ARRAY",
        "items": {
            "type": "OBJECT",
            "properties": {"name": {"type": "STRING"}, "icon": {"type": "STRING"}, "queries": {"type": "ARRAY", "items": {"type": "STRING"}}},
            "required": ["name", "icon", "queries"],
        },
    }
    # An enum this long is rejected as "too much branching", so the list goes into the prompt and answers are filtered here.
    system = f"{PLAN_INSTRUCTION}\nДопустимые иконки (icon — строго одно слово из списка): {' '.join(icons)}"
    context = {"Задача": "картинки продуктов", "Продуктов": len(names)}
    items, usage, elapsed = await _generate(system, [{"text": "\n".join(names)}], schema, context, "Подбор картинок")
    plans = parse_plans(items, icons)
    log_event(
        "gemini",
        "info",
        f"Подобраны картинки: {len(plans)}",
        "",
        {**context, "Соответствия": [f"{name} → {plan.icon} · {', '.join(plan.queries)}" for name, plan in plans.items()], **usage_details(usage)},
        elapsed,
    )
    return plans


def parse_choices(items: list[dict], counts: dict[str, int]) -> dict[str, int]:
    """Maps name → 0-based index of the chosen preview; names with no fitting picture are left out."""
    choices = {}
    for item in items:
        name = str(item.get("name") or "")
        try:
            choice = int(item.get("choice"))
        except (TypeError, ValueError):
            continue
        if name in counts and 1 <= choice <= counts[name]:
            choices[name] = choice - 1
    return choices


async def choose_images(groups: list[tuple[str, list[tuple[str, bytes]]]]) -> dict[str, int]:
    """Shows Gemini small previews per product ((name, [(mime, bytes)])) and returns the picked index for each."""
    groups = [(name, previews) for name, previews in groups if previews]
    if not configured() or not groups:
        return {}
    parts: list[dict] = []
    for name, previews in groups:
        parts.append({"text": f"Продукт: {name}"})
        for number, (mime_type, data) in enumerate(previews, start=1):
            parts.append({"text": f"{name} — картинка {number}:"})
            parts.append({"inline_data": {"mime_type": mime_type, "data": base64.b64encode(data).decode("ascii")}})
    schema = {
        "type": "ARRAY",
        "items": {"type": "OBJECT", "properties": {"name": {"type": "STRING"}, "choice": {"type": "INTEGER"}}, "required": ["name", "choice"]},
    }
    context = {"Задача": "выбор картинок", "Продуктов": len(groups), "Превью": sum(len(previews) for _, previews in groups)}
    items, usage, elapsed = await _generate(CHOOSE_INSTRUCTION, parts, schema, context, "Выбор картинок")
    choices = parse_choices(items, {name: len(previews) for name, previews in groups})
    log_event(
        "gemini",
        "info",
        f"Выбраны картинки: {len(choices)} из {len(groups)}",
        "",
        {**context, "Выбор": [f"{name} → {choices[name] + 1 if name in choices else 'нет'}" for name, _ in groups], **usage_details(usage)},
        elapsed,
    )
    return choices
