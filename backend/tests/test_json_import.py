"""Проверки разбора JSON импорта."""

from datetime import date
from types import SimpleNamespace

import pytest

from app.services.ids import entry_sort_key
from app.services.json_import import assign_missing_ids, parse_entries

SAMPLE = """
1. 2026-12-17_19-02-00_1.json — Кофе
{
  "id": "2026-12-17_19-02-00_1",
  "recorded_at": "2026-12-17T19:02:00+05:00",
  "entry_type": "drink",
  "item_name": "Кофе (основа, 2 чашки)",
  "amount_text": "~400 мл",
  "grams_est": 400,
  "calories": 8,
  "protein": 0.4,
  "fat": 0.0,
  "carbs": 0.8,
  "photo": ""
}
2. notes {not json}
{
  "id": "2026-12-17_19-02-00_2",
  "recorded_at": "2026-12-17T19:02:00+05:00",
  "entry_type": "food",
  "item_name": "Сыр Королевский",
  "amount_text": "3 ломтика",
  "grams_est": 45,
  "calories": 158,
  "calories_dev": 20,
  "protein": 11.2,
  "fat": 12.6,
  "carbs": 0,
  "fiber": 0.5
}
"""


def entries_of(text: str):
    """Достаёт разобранные записи из текста импорта."""
    return [entry for entry, _ in parse_entries(text)]


def test_loose_text_fills_date_and_ignores_unknown_fields():
    """Свободный текст получает дату, лишние поля отбрасываются."""
    entries = entries_of(SAMPLE)
    assert [entry.item_name for entry in entries] == ["Кофе (основа, 2 чашки)", "Сыр Королевский"]
    assert entries[0].consumed_date == date(2026, 12, 17)
    assert entries[0].entry_type == "drink"
    assert entries[0].fiber == 0
    assert entries[1].calories_dev == 20
    assert entries[1].fiber == 0.5


def test_array_object_and_entries_wrapper():
    """Принимаются массив, один объект и обёртка entries."""
    one = entries_of(
        '{"id":"2026-12-17_19-02-00_3","recorded_at":"2026-12-17T19:02:00+05:00","entry_type":"food","item_name":"Хлеб","grams_est":35,"calories":84,"protein":2.8,"fat":0.4,"carbs":17.2}'
    )
    assert len(one) == 1
    many = entries_of(
        '[{"id":"2026-12-17_19-02-00_4","recorded_at":"2026-12-17T19:02:00+05:00","entry_type":"drink","item_name":"Сидр","grams_est":500,"calories":240,"protein":0,"fat":0,"carbs":22.5}]'
    )
    assert many[0].item_name == "Сидр"
    wrapped = entries_of(
        '{"backup_version":"2.0","date":"2026-12-17","entries":[{"recorded_at":"2026-12-17T08:00:00+05:00","entry_type":"food","item_name":"Овсянка","calories":300}]}'
    )
    assert wrapped[0].item_name == "Овсянка"
    assert wrapped[0].id is None


def test_missing_ids_are_allocated_without_collisions():
    """Записям без id выдаются свободные идентификаторы."""
    parsed = parse_entries(
        """[
        {"recorded_at":"2026-12-17T08:00:00+05:00","entry_type":"food","item_name":"Овсянка","calories":300},
        {"recorded_at":"2026-12-17T08:00:00+05:00","entry_type":"drink","item_name":"Чай","calories":0},
        {"id":"2026-12-17_08-00-00_3","recorded_at":"2026-12-17T08:00:00+05:00","entry_type":"food","item_name":"Сахар","calories":20}
        ]"""
    )
    result = assign_missing_ids(parsed, {"2026-12-17_08-00-00"})
    ids = [entry.id for entry, _ in result]
    assert ids == ["2026-12-17_08-00-00_2", "2026-12-17_08-00-00_4", "2026-12-17_08-00-00_3"]
    assert result[0][1]["id"] == "2026-12-17_08-00-00_2"


def test_naive_time_is_read_in_user_zone():
    """Время без пояса считается временем пользователя."""
    entry = entries_of('{"recorded_at":"2026-12-17T23:30:00","entry_type":"food","item_name":"Кефир","calories":50}')[0]
    assert entry.recorded_at.utcoffset().total_seconds() == 5 * 3600
    assert entry.consumed_date == date(2026, 12, 17)


def test_invalid_object_names_its_position():
    """Ошибка называет номер плохой записи."""
    text = SAMPLE + '\n{"id":"bad","recorded_at":"2026-12-17T19:02:00+05:00","entry_type":"food","item_name":"Сахар","grams_est":1,"calories":1,"protein":0,"fat":0,"carbs":1}'
    with pytest.raises(ValueError, match="3:"):
        parse_entries(text)


def test_empty_input_is_rejected():
    """Пустой импорт отклоняется."""
    with pytest.raises(ValueError):
        parse_entries("   ")
    with pytest.raises(ValueError):
        parse_entries("[]")


def test_numeric_suffix_sorts_ten_after_two():
    """Суффикс id сортируется как число: 10 идёт после 2."""
    rows = [
        SimpleNamespace(id="2026-12-17_19-02-00_10", recorded_at=1),
        SimpleNamespace(id="2026-12-17_19-02-00_2", recorded_at=1),
        SimpleNamespace(id="2026-12-17_19-02-00_1", recorded_at=1),
    ]
    ordered = [row.id for row in sorted(rows, key=entry_sort_key)]
    assert ordered == [
        "2026-12-17_19-02-00_1",
        "2026-12-17_19-02-00_2",
        "2026-12-17_19-02-00_10",
    ]


def test_duplicate_id_is_rejected():
    """Повтор одного id в файле отклоняется."""
    text = """
    {"id":"2026-12-17_19-02-00_1","recorded_at":"2026-12-17T19:02:00+05:00","entry_type":"drink","item_name":"Кофе","grams_est":1,"calories":1,"protein":0,"fat":0,"carbs":0}
    {"id":"2026-12-17_19-02-00_1","recorded_at":"2026-12-17T19:02:00+05:00","entry_type":"drink","item_name":"Чай","grams_est":1,"calories":1,"protein":0,"fat":0,"carbs":0}
    """
    with pytest.raises(ValueError, match="повторяет запись 1"):
        parse_entries(text)
