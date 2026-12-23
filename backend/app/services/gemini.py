"""Запросы к Gemini: разбор еды из чата, фразы отчёта и подбор иконок продуктов."""

import asyncio
import json
import time
from dataclasses import dataclass
from datetime import date, datetime

import httpx
from pydantic import ValidationError

from app.core.config import get_settings
from app.core.timeutil import iso_seconds
from app.schemas.nutrition import EntryCreate
from app.services import gemini_models, network
from app.services.applog import log_event
from app.services.catalog import name_key

TIMEOUT = httpx.Timeout(60.0, connect=10.0)
HISTORY_LIMIT = 12
# Background jobs (picture search) wait out "high demand" answers instead of giving up for minutes.
BUSY_STATUSES = (429, 503)
BUSY_PAUSES = (5, 15, 40)
REFERENCE_LIMIT = 200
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
- Если спрашивают, что ещё поесть или выпить сегодня («что поесть», «что съесть на ужин», «чем добрать белок») — entries пустой, ничего не записывай.
  Смотри «Осталось на сегодня». Сначала предложи 1–3 блюда из меню пользователя, которые влезают в остаток калорий и закрывают то, чего не хватает (чаще всего белок и клетчатку), — названия пиши как в меню, с порцией и HP.
  Если подходящих блюд в меню нет или меню пустое — так и скажи и предложи 1–3 своих простых варианта с примерным весом и HP.
  Если лимит уже набран — честно скажи и предложи разве что овощи, воду или чай без сахара. Напомни, сколько воды осталось выпить, если её не добрано.
  В этом случае reply — 2–5 коротких строк, без markdown.
- reply — одна короткая фраза по-русски о том, что записано. Цифры калорий для записанного НЕ пиши — их покажет приложение. Без markdown."""


class GeminiError(RuntimeError):
    """Gemini не ответил или вернул то, что нельзя записать в журнал."""


@dataclass
class ChatImage:
    """Вложение чата: фото или голосовое в base64 вместе с типом файла."""

    mime_type: str
    data_base64: str


@dataclass
class Reference:
    """Сохранённое блюдо меню: его состав на грамм важнее догадки модели."""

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
    """Ответ модели, уже разложенный на реплику и записи журнала."""

    reply: str
    entries: list[EntryCreate]
    sources: list[str]


def catalog_note(names: list[str]) -> str:
    """Строка промпта со списком каталога, чтобы модель писала уже известные названия."""
    if not names:
        return ""
    return "Каталог продуктов пользователя (если позиция — один из них, item_name пиши в точности так): " + "; ".join(names)


def reference_note(references: list[Reference]) -> str:
    """Строка промпта с составом блюд меню. По ней модель узнаёт сохранённые порции."""
    if not references:
        return ""
    lines = [
        f"{ref.name}: {round(ref.calories / ref.grams * 100)} ккал, Б {ref.protein / ref.grams * 100:.1f}, "
        f"Ж {ref.fat / ref.grams * 100:.1f}, У {ref.carbs / ref.grams * 100:.1f} на 100 г"
        for ref in references[:REFERENCE_LIMIT]
    ]
    return "Личный справочник пользователя:\n" + "\n".join(lines)


def number(item: dict, key: str, limit: float) -> float:
    """Достаёт число из ответа модели и обрезает его разумным пределом. Мусор превращается в ноль."""
    try:
        value = float(item.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0
    return min(max(value, 0.0), limit)


def portion(item: dict, grams: float, reference: Reference | None) -> tuple[dict, str]:
    """Переводит состав на 100 г в порцию. Считает приложение, а не модель. Блюдо меню перекрывает оценку Gemini."""
    if reference is not None:
        scale = grams / reference.grams
        values = {key: getattr(reference, key) * scale for key in ("calories", "calories_dev", "protein", "fat", "carbs", "fiber")}
        return {key: round(value, 1) for key, value in values.items()}, "menu"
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
    """Есть ли чем звать Gemini: прокси в режиме прокси или ключ при прямом доступе."""
    return network.use_proxy() if network.proxy_wanted() else bool(gemini_models.direct_keys())


def not_configured_reason() -> str:
    """Почему чат сейчас недоступен. Текст показывается пользователю и пишется в журнал."""
    if network.proxy_wanted():
        return "Gemini не настроен: включён режим прокси, но GEMINI_PROXY_URL и GEMINI_PROXY_TOKEN не заданы на сервере"
    return "Gemini не настроен: режим прокси выключен, а GEMINI_API_KEY не задан на сервере"


def endpoint(route: gemini_models.Route, operation: str = "generateContent") -> tuple[str, dict[str, str]]:
    """Адрес и заголовки запроса: через прокси или напрямую, с нужным ключом и моделью."""
    settings = get_settings()
    path = f"v1beta/models/{route.model}:{operation}"
    if network.use_proxy():
        return f"{network.proxy_base()}/api/proxy?path={path}", {"x-proxy-token": settings.gemini_proxy_token, "x-gemini-key-slot": str(route.slot)}
    keys = gemini_models.direct_keys()
    return GOOGLE_API + path, {"x-goog-api-key": keys[route.slot - 1] if route.slot <= len(keys) else ""}


def remaining_note(targets: dict, eaten: dict) -> str:
    """Сколько осталось до норм дня. Перебор пишется как превышение."""
    left = targets["daily_calorie_target"] - eaten["calories"]
    calories = f"до лимита {round(left)} HP" if left >= 0 else f"лимит превышен на {round(-left)} HP"
    floor = targets["calorie_corridor_min"] - eaten["calories"]
    if floor > 0:
        calories += f", до нижней границы коридора {round(floor)} HP"
    parts = [calories]
    for key, target, label in (("protein", "protein_target_g", "белки"), ("fat", "fat_target_g", "жиры"), ("carbs", "carbs_target_g", "углеводы"), ("fiber", "fiber_target_g", "клетчатка")):
        if key in eaten:
            parts.append(f"{label} {round(max(targets[target] - eaten[key], 0))} г")
    if "liquid_ml" in eaten:
        parts.append(f"вода {round(max(targets['daily_water_target_ml'] - eaten['liquid_ml'], 0))} мл")
    return "Осталось на сегодня: " + ", ".join(parts) + "."


def context_note(day: date, now: datetime, targets: dict, eaten: dict) -> str:
    """Контекст дня для модели: время, нормы и сколько уже съедено."""
    return (
        f"Сейчас {iso_seconds(now)} (Asia/Qyzylorda). Записи пойдут в день {day.isoformat()}. "
        f"Нормы: HP {targets['calorie_corridor_min']}–{targets['daily_calorie_target']}, белки {targets['protein_target_g']} г, "
        f"жиры {targets['fat_target_g']} г, углеводы {targets['carbs_target_g']} г, клетчатка {targets['fiber_target_g']} г, вода {targets['daily_water_target_ml']} мл. "
        f"Уже съедено за день: {round(eaten['calories'])} HP, Б {round(eaten['protein'])}, Ж {round(eaten['fat'])}, У {round(eaten['carbs'])}. "
        + remaining_note(targets, eaten)
    )


def menu_note(dishes) -> str:
    """Блюда меню как готовые порции, чтобы модель могла предложить, что ещё съесть."""
    lines = [
        f"{row.name}" + (f" ({row.amount_text})" if row.amount_text else "")
        + f": {round(row.calories)} HP, Б {round(row.protein)}, Ж {round(row.fat)}, У {round(row.carbs)}, клетчатка {round(row.fiber)}"
        for row in dishes[:REFERENCE_LIMIT]
    ]
    return ("Меню пользователя (готовые порции):\n" + "\n".join(lines)) if lines else "В меню пользователя нет блюд."


def build_request(text: str, image: ChatImage | None, history: list[tuple[str, str]], note: str) -> dict:
    """Собирает запрос чата: инструкция, история, новое сообщение и вложение."""
    contents = [{"role": "model" if role == "bot" else "user", "parts": [{"text": message}]} for role, message in history[-HISTORY_LIMIT:] if message]
    voice = image is not None and image.mime_type.startswith("audio/")
    default = "Это голосовое сообщение: пойми, что я съел или выпил, и запиши." if voice else "Что на фото? Запиши."
    parts: list[dict] = [{"text": f"[{note}]\n{text or default}"}]
    if image is not None:
        parts.append({"inline_data": {"mime_type": image.mime_type, "data": image.data_base64}})
    contents.append({"role": "user", "parts": parts})
    return {
        "system_instruction": {"parts": [{"text": INSTRUCTION}]},
        "contents": contents,
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": RESPONSE_SCHEMA, "temperature": 0},
    }


def parse_response(body: dict, day: date, fallback_time: datetime, references: list[Reference] | None = None) -> Analysis:
    """Разбирает JSON модели в записи журнала. Калории порции считает само приложение."""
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
    catalog_names: list[str] | None = None,
) -> Analysis:
    """Отправляет сообщение чата в Gemini и возвращает разобранные записи."""
    if not configured():
        log_event("gemini", "error", "Gemini не настроен", not_configured_reason())
        raise GeminiError(not_configured_reason())
    request = build_request(text, image, history, "\n".join(filter(None, [note, catalog_note(catalog_names or []), reference_note(references or [])])))
    asked = {
        "Сообщение": text or "(только фото)",
        "Вложение": ("голосовое" if image.mime_type.startswith("audio/") else "фото") if image else "нет",
        "Реплик в истории": len(history[-HISTORY_LIMIT:]),
        "Продуктов в каталоге": len(catalog_names or []),
        "Блюд в справочнике": len(references or []),
    }
    response, elapsed, model = await call("smart", request, asked)
    asked["Модель"] = model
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


SOURCE_NOTE = {"menu": " (из меню)", "preset": " (из меню)", "adjusted": " (сверено с БЖУ)"}
PROXY_STATUS = {
    200: "OK",
    400: "запрос отклонён",
    401: "неверный токен прокси",
    403: "доступ запрещён",
    404: "модель или путь не найдены",
    405: "метод не разрешён",
    429: "лимит Gemini исчерпан",
    500: "ошибка на стороне прокси или Gemini",
    501: "ключ этого слота не задан на прокси",
    502: "прокси не достучался до Gemini",
    503: "Gemini перегружен",
    504: "таймаут",
}


def upstream_error(response: httpx.Response) -> str:
    """Короткий текст ошибки из ответа Gemini или прокси для журнала и пользователя."""
    try:
        body = response.json()
        message = body.get("error", {}).get("message") if isinstance(body.get("error"), dict) else body.get("error")
    except ValueError:
        message = None
    return str(message or response.text or response.reason_phrase)[:300]


async def post(url: str, headers: dict[str, str], payload: dict, operation: str, context: dict) -> tuple[httpx.Response, float]:
    """Один запрос к Gemini. Если шли через прокси, пишет отдельную запись в журнал прокси."""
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


async def call(task: str, payload: dict, context: dict) -> tuple[httpx.Response, float, str]:
    """Перебирает модели задачи по порядку: лимит, перегрузка или снятая модель передают запрос следующей."""
    response: httpx.Response | None = None
    elapsed, label = 0.0, ""
    for route in gemini_models.order(task):
        label = route.label()
        url, headers = endpoint(route)
        response, elapsed = await post(url, headers, payload, "generateContent", {**context, "Модель": label})
        if response.status_code == 200:
            gemini_models.mark_ok(task, route)
            break
        missing_slot = response.status_code == gemini_models.MISSING_SLOT
        if not missing_slot and (response.status_code not in gemini_models.SWITCH_STATUSES or not reached_gemini(response)):
            break
        state = gemini_models.pause(route, response)
        log_event(
            "gemini",
            "warning",
            f"{label}: {response.status_code}, переключаюсь дальше",
            f"{state.reason}, пауза до {gemini_models.paused_until(route)}. {upstream_error(response)}",
            context,
            elapsed,
        )
    assert response is not None
    return response, elapsed, label


def log_proxy(response: httpx.Response, elapsed: float, operation: str, sent: int) -> None:
    """Пишет в журнал прокси, дошёл ли запрос до Gemini и сколько заняли сеть и модель."""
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
    """Отличает отказ самой модели от сбоя прокси. От этого зависит, переключать ли модель."""
    if response.status_code == 502:
        return False
    try:
        return isinstance(response.json().get("error"), dict)
    except (ValueError, AttributeError):
        return False


async def check_connection() -> dict:
    """Дешёвая проверка связи через подсчёт токенов, без траты квоты генерации."""
    if not configured():
        return {"ok": False, "message": not_configured_reason()}
    url, headers = endpoint(gemini_models.order("light")[0], "countTokens")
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


QUERIES_INSTRUCTION = """Для каждого продукта или блюда из списка дай 1–3 английских слова для поиска иконки по её названию.
Названия иконок — простые английские слова: olive-oil, oats, stew, sausage, pot-of-food, hot-beverage, cheese-wedge, salt, herb.
Давай простые слова, которые могут встретиться в таком названии: сам продукт по-английски и его общую категорию.
Примеры: «Борщ» → ["soup", "stew"], «Гречка» → ["rice", "bowl"], «Масло растительное» → ["oil", "olive"], «Перец чёрный молотый» → ["pepper", "salt", "herb"], «Кофе с молоком» → ["coffee", "beverage"].
name повторяй в точности как во входном списке."""

ICON_INSTRUCTION = """Для каждого продукта выбери одну иконку, которая лучше всего его изображает.
Иконки записаны как набор:имя (iconito — набор иконок еды, noto — эмодзи). Отвечай ссылкой целиком, например iconito:olive-oil.
Выбирать можно только из общего списка или из найденных для этого продукта (они перечислены рядом с ним).
Главное правило: нельзя подставлять другой продукт, который просто похож по названию или виду. Чёрный перец — не болгарский и не острый перец, растительное масло — не вода и не капля, соль — не сахар, кефир — не вода.
Если точной иконки нет — бери общую иконку той же категории:
специи, соль, перец, приправы → noto:salt; растительное или любое масло для готовки → iconito:olive-oil; сливочное масло → noto:butter;
кисломолочное (кефир, айран, ряженка, творог, сметана) → iconito:yogurt или noto:glass-of-milk; каши и крупы → iconito:oats или iconito:rice-bowl;
супы → iconito:soup; тушёное, рагу, плов → iconito:stew; колбаса, сосиски → iconito:sausage; мука и выпечка из муки → iconito:flour или iconito:bread;
чай → iconito:tea; кофе → iconito:coffee; вода → iconito:water; сахар → iconito:sugar.
Если при этом в наборах есть точная иконка (например iconito:garlic для чеснока) — она всегда лучше общей.
Если ничего честно не подходит — icon = "", тогда поставят нейтральную тарелку. name повторяй в точности как во входных данных."""


async def _generate(system: str, parts: list[dict], schema: dict, context: dict, title: str) -> tuple[list, dict, float]:
    """Фоновый запрос к лёгкой модели. При перегрузке ждёт и пробует снова."""
    request = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema, "temperature": 0},
    }
    for pause in (*BUSY_PAUSES, 0):
        response, elapsed, model = await call("light", request, context)
        if response.status_code not in BUSY_STATUSES or not pause:
            break
        await asyncio.sleep(pause)
    context["Модель"] = model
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
    """Токены ответа для журнала. Служебное поле суммы наружу не показывается."""
    return {
        "Токены: запрос / ответ": f"{usage.get('promptTokenCount', 0)} / {usage.get('candidatesTokenCount', 0)}",
        "_tokens": int(usage.get("totalTokenCount") or 0),
    }


SUPPORT_INSTRUCTION = """Ты — тёплый и тактичный помощник дневника питания. Тебе дают итоги прошедшего дня: что человек съел, калории и БЖУ против нормы, воду.
Напиши одну-две короткие фразы по-русски, обращаясь на «ты»: поддержи, отметь, что получилось хорошо, и мягко подскажи одну вещь на завтра, если есть что улучшить.
Без упрёков, без цифр калорий, без markdown, можно один эмодзи. Верни массив из одного объекта {"phrase": "..."}."""


async def _phrase(instruction: str, text: str, task: str, limit: int = 400) -> str:
    """Короткая фраза от Gemini. Если модель недоступна, возвращает пустую строку."""
    if not configured():
        return ""
    schema = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"phrase": {"type": "STRING"}}, "required": ["phrase"]}}
    context = {"Задача": task}
    try:
        items, usage, elapsed = await _generate(instruction, [{"text": text}], schema, context, task.capitalize())
    except GeminiError:
        return ""
    phrase = str(items[0].get("phrase") or "").strip()[:limit] if items else ""
    log_event("gemini", "info", task.capitalize(), phrase, {**context, **usage_details(usage)}, elapsed)
    return phrase


async def support_phrase(summary: str) -> str:
    """Короткая поддерживающая фраза для ежедневного отчёта."""
    return " ".join((await _phrase(SUPPORT_INSTRUCTION, summary, "фраза для отчёта за день")).split())


def parse_queries(items: list[dict]) -> dict[str, list[str]]:
    """Достаёт из ответа модели английские слова для поиска иконки."""
    queries = {}
    for item in items:
        name = str(item.get("name") or "")
        words = [" ".join(str(word).lower().split())[:40] for word in item.get("queries") or [] if str(word).strip()][:3]
        if name and words:
            queries[name] = words
    return queries


async def plan_icon_queries(names: list[str]) -> dict[str, list[str]]:
    """Английские слова для поиска иконок, один запрос на всю пачку продуктов."""
    if not configured() or not names:
        return {}
    schema = {
        "type": "ARRAY",
        "items": {
            "type": "OBJECT",
            "properties": {"name": {"type": "STRING"}, "queries": {"type": "ARRAY", "items": {"type": "STRING"}}},
            "required": ["name", "queries"],
        },
    }
    context = {"Задача": "поиск иконок", "Продуктов": len(names)}
    items, usage, elapsed = await _generate(QUERIES_INSTRUCTION, [{"text": "\n".join(names)}], schema, context, "Поиск иконок")
    queries = parse_queries(items)
    log_event("gemini", "info", f"Слова для поиска иконок: {len(queries)}", "", {**context, "Запросы": [f"{name} → {', '.join(words)}" for name, words in queries.items()], **usage_details(usage)}, elapsed)
    return queries


def parse_icon_choices(items: list[dict], allowed: dict[str, set[str]]) -> dict[str, str]:
    """Оставляет только те ответы, где названа иконка из предложенных этому продукту."""
    choices = {}
    for item in items:
        name, icon = str(item.get("name") or ""), str(item.get("icon") or "")
        if name in allowed and icon in allowed[name]:
            choices[name] = icon
    return choices


async def choose_icons(offers: list[tuple[str, list[str]]], pool: list[str]) -> dict[str, str]:
    """Просит модель выбрать иконку из найденных и из общего списка еды и напитков."""
    if not configured() or not offers:
        return {}
    lines = [f"{name}" + (f" — найдено: {', '.join(found)}" if found else "") for name, found in offers]
    schema = {
        "type": "ARRAY",
        "items": {"type": "OBJECT", "properties": {"name": {"type": "STRING"}, "icon": {"type": "STRING"}}, "required": ["name", "icon"]},
    }
    system = f"{ICON_INSTRUCTION}\nОбщий список иконок: {' '.join(pool)}"
    context = {"Задача": "выбор иконок", "Продуктов": len(offers)}
    items, usage, elapsed = await _generate(system, [{"text": "\n".join(lines)}], schema, context, "Выбор иконок")
    choices = parse_icon_choices(items, {name: set(pool) | set(found) for name, found in offers})
    log_event(
        "gemini",
        "info",
        f"Выбраны иконки: {len(choices)} из {len(offers)}",
        "",
        {**context, "Выбор": [f"{name} → {choices.get(name, 'нет')}" for name, _ in offers], **usage_details(usage)},
        elapsed,
    )
    return choices
