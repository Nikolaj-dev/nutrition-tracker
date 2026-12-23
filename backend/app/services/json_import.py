"""Разбор JSON импорта: файл, заметка Gemini или дневное зеркало.

Проверяются все записи сразу. При любой ошибке ничего не пишется.
"""

import json

from pydantic import ValidationError

from app.schemas.nutrition import EntryIn
from app.services.ids import allocate_entry_id

MAX_ENTRIES = 500


def parse_entries(text: str) -> list[tuple[EntryIn, dict]]:
    """Проверяет текст и возвращает записи вместе с исходным объектом. Ошибка одной записи отменяет весь импорт."""
    raw_items = _extract_objects(text)
    parsed: list[tuple[EntryIn, dict]] = []
    errors: list[str] = []
    seen: dict[str, int] = {}
    for index, raw in enumerate(raw_items, start=1):
        try:
            entry = EntryIn.model_validate(raw)
        except ValidationError as exc:
            errors.append(f"{index}: {brief_error(exc)}")
            continue
        if entry.id is not None:
            previous = seen.get(entry.id)
            if previous is not None:
                errors.append(f"{index}: id {entry.id} повторяет запись {previous}")
                continue
            seen[entry.id] = index
        parsed.append((entry, raw))
    if errors:
        raise ValueError("Не удалось разобрать: " + "; ".join(errors))
    return parsed


def assign_missing_ids(parsed: list[tuple[EntryIn, dict]], taken: set[str]) -> list[tuple[EntryIn, dict]]:
    """Выдаёт id записям, у которых его не было, и записывает этот id в исходный объект."""
    used = set(taken) | {entry.id for entry, _ in parsed if entry.id}
    result: list[tuple[EntryIn, dict]] = []
    for entry, raw in parsed:
        if entry.id is None:
            entry.id = allocate_entry_id(entry.recorded_at, used)
            used.add(entry.id)
        if raw.get("id") != entry.id:
            raw = {**raw, "id": entry.id}
        result.append((entry, raw))
    return result


def _extract_objects(text: str) -> list[dict]:
    """Достаёт записи из объекта, списка или {"entries": [...]}. Если JSON битый, ищет объекты внутри текста."""
    stripped = text.strip().lstrip("\ufeff")
    if not stripped:
        raise ValueError("Пустой JSON")
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        objects = _scan_objects(stripped)
    else:
        if isinstance(parsed, dict) and isinstance(parsed.get("entries"), list):
            objects = parsed["entries"]
        elif isinstance(parsed, dict):
            objects = [parsed]
        elif isinstance(parsed, list):
            objects = parsed
        else:
            raise ValueError("JSON должен быть объектом, списком объектов или {\"entries\": [...]}")
    if not objects:
        raise ValueError("В JSON нет записей")
    if len(objects) > MAX_ENTRIES:
        raise ValueError(f"За один раз можно записать не больше {MAX_ENTRIES} записей")
    for item in objects:
        if not isinstance(item, dict):
            raise ValueError("Каждая запись должна быть JSON-объектом")
    return objects


def _scan_objects(text: str) -> list[dict]:
    """Ищет JSON-объекты в тексте, где вокруг записей есть лишние слова, например ответ Gem."""
    decoder = json.JSONDecoder()
    found: list[dict] = []
    index = 0
    while True:
        start = text.find("{", index)
        if start < 0:
            break
        try:
            value, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            index = start + 1
            continue
        if isinstance(value, dict):
            if isinstance(value.get("entries"), list):
                found.extend(value["entries"])
            else:
                found.append(value)
        index = end
    if not found:
        raise ValueError("В тексте нет JSON-объектов")
    return found


def brief_error(exc: ValidationError) -> str:
    """Короткая причина отказа: номер записи уже добавлен снаружи, здесь поле и текст ошибки."""
    first = exc.errors()[0]
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = str(first.get("msg", "проверьте поля"))
    if location:
        return f"{location}: {message}"
    return message
