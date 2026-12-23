"""Идентификаторы записей журнала.

Id собирается из времени записи, чтобы повторный импорт того же момента не плодил дубли.
Если в одну секунду уже есть запись, к id добавляется номер: ..._2, ..._3.
"""

import re
from datetime import datetime

from app.core.timeutil import as_zone

ENTRY_ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}(?:_\d+)?$")


def entry_sort_key(entry) -> tuple:
    """Порядок записей одного дня: сначала время, затем номер при совпадении секунды."""
    match = re.search(r"_(\d+)$", entry.id)
    suffix = int(match.group(1)) if match else 0
    return (entry.recorded_at, suffix, entry.id)


def entry_id_base(recorded_at: datetime) -> str:
    """Базовый id по времени записи в поясе приложения, без суффикса."""
    return as_zone(recorded_at).strftime("%Y-%m-%d_%H-%M-%S")


def allocate_entry_id(recorded_at: datetime, taken: set[str]) -> str:
    """Свободный id для новой записи: базовый или с первым незанятым номером."""
    base = entry_id_base(recorded_at)
    if base not in taken:
        return base
    suffix = 2
    while f"{base}_{suffix}" in taken:
        suffix += 1
    return f"{base}_{suffix}"


def id_prefix_pattern(base: str) -> str:
    """Шаблон LIKE для всех id этой секунды. Подчёркивания экранируются, иначе LIKE примет их за любой символ."""
    escaped = base.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%"
