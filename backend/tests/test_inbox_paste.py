from datetime import date
from types import SimpleNamespace

import pytest

from app.services.ids import entry_sort_key
from app.services.inbox_paste import parse_inbox_text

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
  "protein": 11.2,
  "fat": 12.6,
  "carbs": 0,
  "photo": ""
}
"""


def test_pasted_gemini_text_fills_date_and_skips_empty_photo():
    entries = parse_inbox_text(SAMPLE)
    assert [entry.item_name for entry in entries] == ["Кофе (основа, 2 чашки)", "Сыр Королевский"]
    assert entries[0].consumed_date == date(2026, 12, 17)
    assert entries[0].photo_file_id is None
    assert entries[0].entry_type == "drink"
    assert entries[1].calories == 158


def test_array_and_single_object():
    one = parse_inbox_text(
        '{"id":"2026-12-17_19-02-00_3","recorded_at":"2026-12-17T19:02:00+05:00","entry_type":"food","item_name":"Хлеб","grams_est":35,"calories":84,"protein":2.8,"fat":0.4,"carbs":17.2}'
    )
    assert len(one) == 1
    many = parse_inbox_text(
        '[{"id":"2026-12-17_19-02-00_4","recorded_at":"2026-12-17T19:02:00+05:00","entry_type":"drink","item_name":"Сидр","grams_est":500,"calories":240,"protein":0,"fat":0,"carbs":22.5}]'
    )
    assert many[0].item_name == "Сидр"


def test_invalid_object_names_its_position():
    text = SAMPLE + '\n{"id":"bad","recorded_at":"2026-12-17T19:02:00+05:00","entry_type":"food","item_name":"Сахар","grams_est":1,"calories":1,"protein":0,"fat":0,"carbs":1}'
    with pytest.raises(ValueError, match="3:"):
        parse_inbox_text(text)


def test_numeric_suffix_sorts_ten_after_two():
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
    text = """
    {"id":"2026-12-17_19-02-00_1","recorded_at":"2026-12-17T19:02:00+05:00","entry_type":"drink","item_name":"Кофе","grams_est":1,"calories":1,"protein":0,"fat":0,"carbs":0}
    {"id":"2026-12-17_19-02-00_1","recorded_at":"2026-12-17T19:02:00+05:00","entry_type":"drink","item_name":"Чай","grams_est":1,"calories":1,"protein":0,"fat":0,"carbs":0}
    """
    with pytest.raises(ValueError, match="повторяет запись 1"):
        parse_inbox_text(text)
