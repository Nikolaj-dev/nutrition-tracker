import json
from datetime import date, datetime

import pytest

from app.core.timeutil import ZONE
from app.services.gemini import GeminiError, build_request, parse_response
from app.services.gdrive import day_path

NOON = datetime(2026, 12, 20, 12, 30, tzinfo=ZONE)


def reply(data: dict) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(data, ensure_ascii=False)}]}}]}


def test_parse_response_builds_validated_entries():
    body = reply(
        {
            "reply": "Записал кофе с молоком: 95 HP.",
            "entries": [
                {"entry_type": "drink", "item_name": "Кофе", "amount_text": "200 мл", "time": "08:15", "grams_est": 200,
                 "calories": 5, "calories_dev": 2, "protein": 0.3, "fat": 0, "carbs": 0, "fiber": 0},
                {"entry_type": "drink", "item_name": "Молоко 3,2%", "amount_text": "100 мл", "time": "", "grams_est": 100,
                 "calories": 60, "calories_dev": 5, "protein": 3, "fat": 3.2, "carbs": 4.7, "fiber": -1},
            ],
        }
    )
    analysis = parse_response(body, date(2026, 12, 20), NOON)

    assert analysis.reply.startswith("Записал")
    assert [entry.item_name for entry in analysis.entries] == ["Кофе", "Молоко 3,2%"]
    assert analysis.entries[0].recorded_at.strftime("%H:%M") == "08:15"
    assert analysis.entries[1].recorded_at == NOON
    assert analysis.entries[1].fiber == 0
    assert all(entry.consumed_date == date(2026, 12, 20) for entry in analysis.entries)


def test_parse_response_without_food_returns_only_reply():
    analysis = parse_response(reply({"reply": "Привет!", "entries": []}), date(2026, 12, 20), NOON)
    assert analysis.entries == []
    assert analysis.reply == "Привет!"


def test_parse_response_rejects_non_json():
    with pytest.raises(GeminiError):
        parse_response({"candidates": [{"content": {"parts": [{"text": "не json"}]}}]}, date(2026, 12, 20), NOON)


def test_build_request_maps_history_and_attaches_photo():
    from app.services.gemini import ChatImage

    request = build_request("гречка 200 г", ChatImage("image/jpeg", "QUJD"), [("user", "кофе"), ("bot", "Записал кофе")], "контекст")

    roles = [content["role"] for content in request["contents"]]
    assert roles == ["user", "model", "user"]
    last = request["contents"][-1]["parts"]
    assert "гречка 200 г" in last[0]["text"] and "контекст" in last[0]["text"]
    assert last[1]["inline_data"] == {"mime_type": "image/jpeg", "data": "QUJD"}
    assert request["generationConfig"]["responseMimeType"] == "application/json"


def test_chat_payload_validation():
    from pydantic import ValidationError

    from app.api.chat import ChatIn

    assert ChatIn.model_validate({"text": "кофе", "date": "2026-12-19"}).date == date(2026, 12, 19)
    with pytest.raises(ValidationError):
        ChatIn.model_validate({"text": "x", "image": {"mime_type": "image/gif", "data": "QUJD"}})


def test_drive_layout_uses_week_start_month():
    assert day_path(date(2027, 1, 2)) == ("2026-12", "2026-12-31_to_2027-01-06", "2027-01-02.json")
    assert day_path(date(2026, 12, 17)) == ("2026-12", "2026-12-17_to_2026-12-23", "2026-12-17.json")
