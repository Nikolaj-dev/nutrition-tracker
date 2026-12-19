from datetime import date
from types import SimpleNamespace

from app.services.frequent import frequent_foods


def entry(name, amount, day, calories, entry_type="food"):
    return SimpleNamespace(
        item_name=name,
        amount_text=amount,
        entry_type=entry_type,
        consumed_date=date.fromisoformat(day),
        grams_est=100,
        calories=calories,
        calories_dev=5,
        protein=1,
        fat=2,
        carbs=3,
        fiber=0,
    )


def test_groups_by_name_and_portion_and_keeps_latest_values():
    newest_first = [
        entry("Кофе с молоком", "100 мл, 2 сахара", "2026-12-20", 95, "drink"),
        entry("Гречка", "1 тарелка", "2026-12-19", 300),
        entry("кофе  с молоком", "100 мл, 2 сахара", "2026-12-18", 90, "drink"),
        entry("Кофе с молоком", "300 мл", "2026-12-17", 150, "drink"),
    ]
    foods = frequent_foods(newest_first, [], limit=10)

    assert [(food["name"], food["amount_text"], food["uses"]) for food in foods] == [
        ("Кофе с молоком", "100 мл, 2 сахара", 2),
        ("Гречка", "1 тарелка", 1),
        ("Кофе с молоком", "300 мл", 1),
    ]
    assert foods[0]["calories"] == 95
    assert foods[0]["last_date"] == "2026-12-20"
    assert foods[0]["entry_type"] == "drink"


def test_skips_saved_presets_and_respects_limit():
    newest_first = [entry("Гречка", "1 тарелка", "2026-12-20", 300), entry("Омлет", "", "2026-12-19", 250), entry("Суп", "", "2026-12-18", 200)]
    saved = [SimpleNamespace(name="гречка", amount_text="1 тарелка")]

    foods = frequent_foods(newest_first, saved, limit=1)

    assert [food["name"] for food in foods] == ["Омлет"]
