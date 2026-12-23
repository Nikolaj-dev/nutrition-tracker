"""Проверки файла плана питания: блюда, продукты и калории."""

import json
from pathlib import Path

from app.services.meal_plan import load_plan, parse_plan, stable_id


def test_plan_file_has_dishes_products_and_calories():
    """Файл по умолчанию даёт блюда с калориями и продукты с порцией."""
    plan = load_plan()
    assert len(plan["dishes"]) > 100
    assert len(plan["products"]) > 50
    dish = next(item for item in plan["dishes"] if item["name"].startswith("Геркулес с бананом"))
    assert dish["calories"] == 520
    assert dish["protein"] == 25
    assert dish["id"] == stable_id(dish["key"])
    assert dish["id"] < 0
    apple = next(item for item in plan["products"] if item["name"] == "Яблоко")
    assert apple["calories_known"] is True
    assert apple["calories"] == 100
    assert apple["amount_text"]


def test_duplicate_dish_names_stay_distinct():
    """Одно название с разным составом получает приписку, чтобы блюда не слиплись."""
    plan = parse_plan({
        "meal_catalogs": {
            "lunches": {"items": [{"id": 1, "name": "Курица + картофель", "nutrition": {"calories_kcal": 660, "protein_g": 40, "fat_g": 20, "carbs_g": 70}, "ingredients": [{"name": "Картофель", "amount": 300, "unit": "г"}]}]},
            "dinners": {"items": [{"id": 1, "name": "Курица + картофель", "nutrition": {"calories_kcal": 650, "protein_g": 45, "fat_g": 22, "carbs_g": 70}, "ingredients": [{"name": "Картофель", "amount": 350, "unit": "г"}]}]},
        }
    })
    names = [dish["name"] for dish in plan["dishes"]]
    assert names == ["Курица + картофель · обед", "Курица + картофель · ужин"]
    assert {dish["calories"] for dish in plan["dishes"]} == {660, 650}


def test_changed_plan_file_is_read_again(tmp_path: Path):
    """Заменённый файл читается заново, без правки кода."""
    path = tmp_path / "meal_plan.json"
    path.write_text(json.dumps({
        "meal_catalogs": {"snacks": {"items": [{"id": 1, "name": "Творог", "nutrition": {"calories_kcal": 180, "protein_g": 20, "fat_g": 5, "carbs_g": 8}, "ingredients": [{"name": "Творог 5%", "amount": 150, "unit": "г"}]}]}}
    }), encoding="utf-8")
    first = load_plan(path)
    assert first["dishes"][0]["name"] == "Творог"
    assert first["dishes"][0]["calories"] == 180

    path.write_text(json.dumps({
        "meal_catalogs": {"snacks": {"items": [{"id": 1, "name": "Творог", "nutrition": {"calories_kcal": 200, "protein_g": 22, "fat_g": 6, "carbs_g": 8}, "ingredients": [{"name": "Творог 5%", "amount": 160, "unit": "г"}]}]}}
    }), encoding="utf-8")
    second = load_plan(path)
    assert second["dishes"][0]["calories"] == 200
