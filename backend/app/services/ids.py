from datetime import datetime

from app.core.timeutil import as_zone

import re

ENTRY_ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}(?:_\d+)?$")


def entry_sort_key(entry) -> tuple:
    match = re.search(r"_(\d+)$", entry.id)
    number = int(match.group(1)) if match else 0
    return (entry.recorded_at, number, entry.id)


def entry_id_base(recorded_at: datetime) -> str:
    return as_zone(recorded_at).strftime("%Y-%m-%d_%H-%M-%S")


def allocate_entry_id(recorded_at: datetime, taken: set[str]) -> str:
    base = entry_id_base(recorded_at)
    if base not in taken:
        return base
    number = 2
    while f"{base}_{number}" in taken:
        number += 1
    return f"{base}_{number}"


def id_prefix_pattern(base: str) -> str:
    escaped = base.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%"
