"""Проверки разбора ответа Gemini и сборки запроса чата."""

import json
from datetime import date, datetime

import pytest

from app.core.timeutil import ZONE
from app.services.gemini import GeminiError, build_request, parse_response
from app.services.gdrive import day_path

NOON = datetime(2026, 12, 20, 12, 30, tzinfo=ZONE)


def reply(data: dict) -> dict:
    """Ответ Gemini с JSON внутри."""
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(data, ensure_ascii=False)}]}}]}


def item(name: str, grams: float, kcal: float, protein: float, fat: float, carbs: float, fiber: float = 0, **extra) -> dict:
    """Одна позиция еды в ответе модели."""
    return {
        "entry_type": "food", "item_name": name, "amount_text": f"{grams} г", "time": "", "grams_est": grams,
        "kcal_100g": kcal, "protein_100g": protein, "fat_100g": fat, "carbs_100g": carbs, "fiber_100g": fiber,
        "uncertainty_pct": 10, **extra,
    }


def test_parse_response_scales_per_100g_values():
    """Состав на 100 г пересчитывается на вес порции."""
    body = reply(
        {
            "reply": "Записал кофе с молоком.",
            "entries": [
                item("Кофе", 200, 2, 0.2, 0, 0.3, entry_type="drink", time="08:15"),
                item("Молоко 3,2%", 100, 60, 3, 3.2, 4.7, -1, entry_type="drink"),
                item("Куриная грудка отварная", 150, 165, 31, 3.6, 0),
            ],
        }
    )
    analysis = parse_response(body, date(2026, 12, 20), NOON)

    assert analysis.reply.startswith("Записал")
    coffee, milk, chicken = analysis.entries
    assert coffee.recorded_at.strftime("%H:%M") == "08:15"
    assert milk.recorded_at == NOON
    assert milk.fiber == 0
    assert chicken.calories == 247.5 and chicken.protein == 46.5
    assert chicken.calories_dev == 24.8
    assert analysis.sources == ["estimate", "estimate", "estimate"]
    assert all(entry.consumed_date == date(2026, 12, 20) for entry in analysis.entries)


def test_water_comes_from_the_water_share_not_the_volume():
    """Вода порции берётся из доли воды, а не из всего объёма."""
    body = reply(
        {
            "reply": "",
            "entries": [
                item("Кофе с молоком", 500, 30, 1.5, 1.5, 2.5, entry_type="drink", water_pct=95),
                item("Коньяк", 50, 240, 0, 0, 0, entry_type="drink", water_pct=0),
                item("Гречка", 200, 110, 3.6, 1.1, 20, water_pct=0),
            ],
        }
    )
    coffee, brandy, buckwheat = parse_response(body, date(2026, 12, 20), NOON).entries
    assert coffee.water_ml == 475
    assert brandy.water_ml == 0 and buckwheat.water_ml == 0


def test_inconsistent_calories_are_reconciled_with_macros():
    """Если калории не сходятся с БЖУ, берётся среднее и растёт погрешность."""
    analysis = parse_response(reply({"reply": "", "entries": [item("Гречка", 200, 50, 3.6, 1.1, 20, 2.7)]}), date(2026, 12, 20), NOON)

    entry = analysis.entries[0]
    assert analysis.sources == ["adjusted"]
    assert entry.calories == pytest.approx((50 + 109.7) / 2 * 2, abs=0.1)
    assert entry.calories_dev > 0.1 * entry.calories


def test_saved_dish_overrides_gemini_estimate():
    """Сохранённое блюдо меню важнее оценки модели."""
    from app.services.gemini import Reference

    dish = Reference("Кофе с молоком", 300, 90, 5, 4, 4, 6, 0)
    body = reply({"reply": "", "entries": [item("кофе  с молоком!", 150, 10, 1, 1, 1)]})
    analysis = parse_response(body, date(2026, 12, 20), NOON, [dish])

    entry = analysis.entries[0]
    assert analysis.sources == ["menu"]
    assert entry.item_name == "Кофе с молоком"
    assert entry.calories == 45 and entry.protein == 2


def test_parse_response_without_food_returns_only_reply():
    """Сообщение без еды даёт только реплику."""
    analysis = parse_response(reply({"reply": "Привет!", "entries": []}), date(2026, 12, 20), NOON)
    assert analysis.entries == []
    assert analysis.reply == "Привет!"


def test_parse_response_rejects_non_json():
    """Ответ не в JSON считается ошибкой."""
    with pytest.raises(GeminiError):
        parse_response({"candidates": [{"content": {"parts": [{"text": "не json"}]}}]}, date(2026, 12, 20), NOON)


def test_menu_wording_reaches_gemini_and_the_bot():
    """Модель и справка бота говорят про меню, а старая пометка источника всё ещё читается."""
    from types import SimpleNamespace

    from app.services.gemini import INSTRUCTION, SOURCE_NOTE, menu_note
    from app.services.telegram import HELP

    assert "пресет" not in INSTRUCTION.lower()
    assert "меню" in INSTRUCTION
    assert menu_note([]) == "В меню пользователя нет блюд."
    note = menu_note([SimpleNamespace(name="Картошка фри", amount_text="150 г", calories=400, protein=5, fat=20, carbs=50, fiber=4)])
    assert note.startswith("Меню пользователя")
    assert "Картошка фри" in note
    assert SOURCE_NOTE["menu"] == " (из меню)"
    assert SOURCE_NOTE["preset"] == " (из меню)"
    assert "пресет" not in HELP.lower()
    assert "меню" in HELP


def test_build_request_maps_history_and_attaches_photo():
    """Запрос содержит историю и приложенное фото."""
    from app.services.gemini import ChatImage

    request = build_request("гречка 200 г", ChatImage("image/jpeg", "QUJD"), [("user", "кофе"), ("bot", "Записал кофе")], "контекст")

    roles = [content["role"] for content in request["contents"]]
    assert roles == ["user", "model", "user"]
    last = request["contents"][-1]["parts"]
    assert "гречка 200 г" in last[0]["text"] and "контекст" in last[0]["text"]
    assert last[1]["inline_data"] == {"mime_type": "image/jpeg", "data": "QUJD"}
    assert request["generationConfig"]["responseMimeType"] == "application/json"


def test_chat_payload_validation():
    """Пустое сообщение без фото не принимается."""
    from pydantic import ValidationError

    from app.api.chat import ChatIn

    assert ChatIn.model_validate({"text": "кофе", "date": "2026-12-19"}).date == date(2026, 12, 19)
    with pytest.raises(ValidationError):
        ChatIn.model_validate({"text": "x", "image": {"mime_type": "image/gif", "data": "QUJD"}})


def test_full_backup_reads_legacy_presets_key():
    """Старая полная копия с ключом presets восстанавливает меню."""
    from app.services.mirror import parse_full_backup

    days, documents = parse_full_backup({
        "format": "anemobook-full-backup",
        "days": [],
        "presets": [{"name": "Картошка фри", "entry_type": "food", "amount_text": "150 г", "grams_est": 150, "calories": 400, "calories_dev": 20, "protein": 5, "fat": 20, "carbs": 50, "fiber": 4}],
    })
    assert days == []
    assert documents["menu"][0]["name"] == "Картошка фри"


def test_drive_layout_uses_week_start_month():
    """Неделя на стыке месяцев лежит в папке месяца, где неделя началась."""
    assert day_path(date(2027, 1, 2)) == ("2026-12", "2026-12-31_to_2027-01-06", "2027-01-02.json")
    assert day_path(date(2026, 12, 17)) == ("2026-12", "2026-12-17_to_2026-12-23", "2026-12-17.json")
