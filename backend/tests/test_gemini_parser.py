from datetime import datetime

from app.core.timeutil import ZONE
from app.services.gemini_parser import ParsedMeal, audio_mime, inbox_document, normalize_meals
from app.schemas.nutrition import InboxEntry


def test_audio_mime_keeps_known_types():
    assert audio_mime("audio/webm;codecs=opus") == "audio/webm"
    assert audio_mime("audio/mp4") == "audio/mp4"
    assert audio_mime("application/octet-stream") == "audio/webm"


def test_normalize_assigns_ids_and_clears_photo():
    moment = datetime(2026, 12, 17, 22, 50, tzinfo=ZONE)
    meals = [
        ParsedMeal(
            id="bad",
            recorded_at="",
            entry_type="drink",
            item_name="Кофе",
            amount_text="200 мл",
            grams_est=200,
            calories=2,
            protein=0.2,
            fat=0,
            carbs=0,
            photo="https://example.test/coffee.jpg",
        ),
        ParsedMeal(
            id="also-bad",
            recorded_at="2026-12-17T22:50:00+05:00",
            entry_type="tea",
            item_name="Молоко",
            amount_text="50 мл",
            grams_est=50,
            calories=27,
            protein=1.5,
            fat=1.5,
            carbs=2.4,
            photo="",
        ),
    ]
    documents = normalize_meals(meals, moment)
    assert [item["id"] for item in documents] == ["2026-12-17_22-50-00_1", "2026-12-17_22-50-00_2"]
    assert documents[0]["photo"] == ""
    assert documents[0]["recorded_at"] == "2026-12-17T22:50:00+05:00"
    assert documents[1]["entry_type"] == "food"
    assert set(documents[0]) == {
        "id",
        "recorded_at",
        "entry_type",
        "item_name",
        "amount_text",
        "grams_est",
        "calories",
        "protein",
        "fat",
        "carbs",
        "photo",
    }


def test_normalize_keeps_a_valid_unique_id():
    moment = datetime(2026, 12, 17, 22, 51, tzinfo=ZONE)
    meals = [
        ParsedMeal(
            id="2026-12-17_22-51-00_4",
            recorded_at="2026-12-17T22:51:00+05:00",
            entry_type="food",
            item_name="Хлеб",
            amount_text="1 ломтик",
            grams_est=35,
            calories=84,
            protein=3,
            fat=1,
            carbs=16,
            photo="",
        )
    ]
    documents = normalize_meals(meals, moment)
    assert documents[0]["id"] == "2026-12-17_22-51-00_4"


def test_inbox_document_has_eleven_fields():
    entry = InboxEntry.model_validate(
        {
            "id": "2026-12-17_22-51-00_1",
            "recorded_at": "2026-12-17T22:51:00+05:00",
            "entry_type": "drink",
            "item_name": "Вода",
            "amount_text": "50 мл",
            "grams_est": 50,
            "calories": 0,
            "protein": 0,
            "fat": 0,
            "carbs": 0,
            "photo": "",
        }
    )
    document = inbox_document(entry)
    assert list(document) == [
        "id",
        "recorded_at",
        "entry_type",
        "item_name",
        "amount_text",
        "grams_est",
        "calories",
        "protein",
        "fat",
        "carbs",
        "photo",
    ]
    assert document["photo"] == ""
