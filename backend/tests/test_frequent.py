"""Проверки частых продуктов из журнала."""

from datetime import date
from types import SimpleNamespace

from app.services.frequent import frequent_foods


def entry(name, amount, day, calories, entry_type="food"):
    """Запись журнала для проверки частых продуктов."""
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


def test_one_card_per_product_with_the_latest_portion():
    """Один продукт даёт одну карточку с последней порцией."""
    newest_first = [
        entry("Кофе с молоком", "100 мл, 2 сахара", "2026-12-20", 95, "drink"),
        entry("Гречка", "1 тарелка", "2026-12-19", 300),
        entry("кофе  с молоком", "100 мл, 2 сахара", "2026-12-18", 90, "drink"),
        entry("Кофе с молоком", "300 мл", "2026-12-17", 150, "drink"),
    ]
    foods = frequent_foods(newest_first, [], limit=10)

    assert [(food["name"], food["amount_text"], food["uses"]) for food in foods] == [
        ("Кофе с молоком", "100 мл, 2 сахара", 3),
        ("Гречка", "1 тарелка", 1),
    ]
    assert foods[0]["calories"] == 95
    assert foods[0]["last_date"] == "2026-12-20"
    assert foods[0]["entry_type"] == "drink"


def test_skips_saved_presets_and_respects_limit():
    """Уже сохранённые блюда меню не повторяются, и список не длиннее лимита."""
    newest_first = [entry("Гречка", "1 тарелка", "2026-12-20", 300), entry("Омлет", "", "2026-12-19", 250), entry("Суп", "", "2026-12-18", 200)]
    saved = [SimpleNamespace(name="гречка", amount_text="2 тарелки")]

    foods = frequent_foods(newest_first, saved, limit=1)

    assert [food["name"] for food in foods] == ["Омлет"]
