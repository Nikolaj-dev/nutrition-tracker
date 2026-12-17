import json

from pydantic import ValidationError

from app.schemas.nutrition import InboxEntry

MAX_ENTRIES = 100


def parse_inbox_text(text: str) -> list[InboxEntry]:
    raw_items = _extract_objects(text)
    entries: list[InboxEntry] = []
    errors: list[str] = []
    seen: dict[str, int] = {}
    for index, raw in enumerate(raw_items, start=1):
        try:
            entry = InboxEntry.model_validate(raw)
        except ValidationError as exc:
            errors.append(f"{index}: {_brief(exc)}")
            continue
        previous = seen.get(entry.id)
        if previous is not None:
            errors.append(f"{index}: id {entry.id} повторяет запись {previous}")
            continue
        seen[entry.id] = index
        entries.append(entry)
    if errors:
        raise ValueError("Не удалось разобрать: " + "; ".join(errors))
    return entries


def _extract_objects(text: str) -> list[dict]:
    stripped = text.strip().lstrip("\ufeff")
    if not stripped:
        raise ValueError("Вставьте JSON")
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        objects = _scan_objects(stripped)
    else:
        if isinstance(parsed, dict):
            objects = [parsed]
        elif isinstance(parsed, list):
            objects = parsed
        else:
            raise ValueError("JSON должен быть объектом или списком объектов")
    if not objects:
        raise ValueError("В тексте нет JSON-объектов")
    if len(objects) > MAX_ENTRIES:
        raise ValueError(f"За один раз можно записать не больше {MAX_ENTRIES} записей")
    for item in objects:
        if not isinstance(item, dict):
            raise ValueError("Каждая запись должна быть JSON-объектом")
    return objects


def _scan_objects(text: str) -> list[dict]:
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
            found.append(value)
        index = end
    if not found:
        raise ValueError("В тексте нет JSON-объектов")
    return found


def _brief(exc: ValidationError) -> str:
    first = exc.errors()[0]
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = str(first.get("msg", "проверьте поля"))
    if location:
        return f"{location}: {message}"
    return message
