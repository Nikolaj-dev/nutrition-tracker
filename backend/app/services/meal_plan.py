"""План питания по умолчанию: блюда, продукты и калории читаются из файла, который можно заменить."""

import hashlib
import json
import re
from pathlib import Path

from app.services.catalog import name_key

PLAN_PATH = Path(__file__).resolve().parents[2] / "data" / "meal_plan.json"

SECTION_LABELS = {
    "breakfasts": "завтрак",
    "lunches": "обед",
    "dinners": "ужин",
    "snacks": "перекус",
    "airfryer_dishes": "аэрогриль",
    "weekly": "неделя",
    "sauces": "соус",
}
SECTION_ORDER = ("user", "breakfasts", "lunches", "dinners", "snacks", "airfryer_dishes", "weekly", "sauces")
DRINK_MARKERS = ("молок", "кефир", "чай", "кофе", "сок", "вода", "какао")
PORTION_RE = re.compile(r"(\d+(?:[.,]\d+)?)(?:\s*[-–]\s*(\d+(?:[.,]\d+)?))?\s*(г|мл)")

_cache: dict | None = None
_mtime: float | None = None


def stable_id(key: str) -> int:
    """Отрицательный id блюда из файла. Свои блюда в базе остаются с положительными id."""
    return -int(hashlib.sha1(key.encode()).hexdigest()[:12], 16)


def _number(value) -> float:
    """Число из файла. Пустое и битое значение считается нулём."""
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _drink(name: str) -> str:
    """Напиток или еда по названию продукта."""
    key = name_key(name)
    return "drink" if any(marker in key for marker in DRINK_MARKERS) else "food"


def _portion(text: str) -> tuple[str, float]:
    """Середина порции из подписи вроде «190-200 г» и её вес или объём."""
    match = PORTION_RE.search(text.replace(",", "."))
    if not match:
        return text, 0.0
    start = float(match.group(1))
    end = float(match.group(2) or start)
    return text, round((start + end) / 2, 1)


def _ingredient_grams(ingredients: list) -> float:
    """Сумма граммов и миллилитров состава. Штуки и «по вкусу» в вес не входят."""
    total = 0.0
    for item in ingredients or []:
        if not isinstance(item, dict):
            continue
        amount = item.get("amount")
        unit = item.get("unit")
        if isinstance(amount, (int, float)) and unit in ("г", "мл"):
            total += float(amount)
    return round(total, 1)


def _dish(key: str, section: str, name: str, nutrition: dict, ingredients: list, amount_text: str, grams: float) -> dict:
    """Блюдо плана в том же виде, в каком меню отдаёт сохранённую порцию."""
    calories = _number(nutrition.get("calories_kcal"))
    return {
        "key": key,
        "id": stable_id(key),
        "section": section,
        "name": name,
        "entry_type": "food",
        "amount_text": amount_text,
        "grams_est": grams,
        "calories": calories,
        "calories_dev": round(calories * 0.05, 1),
        "protein": _number(nutrition.get("protein_g")),
        "fat": _number(nutrition.get("fat_g")),
        "carbs": _number(nutrition.get("carbs_g")),
        "fiber": _number(nutrition.get("fiber_g")),
        "water_ml": None,
        "ingredients": ingredients or [],
    }


def _label_duplicates(dishes: list[dict]) -> None:
    """Одинаковые названия с разным составом получают приписку приёма пищи или калорий."""
    groups: dict[str, list[dict]] = {}
    for dish in dishes:
        groups.setdefault(name_key(dish["name"]), []).append(dish)
    for group in groups.values():
        if len(group) < 2:
            continue
        sections = {dish["section"] for dish in group}
        for dish in group:
            label = SECTION_LABELS.get(dish["section"], dish["section"])
            if len(sections) == len(group):
                dish["name"] = f"{dish['name']} · {label}"
            else:
                dish["name"] = f"{dish['name']} · {label} · {round(dish['calories'])}"


def _catalog_dishes(document: dict) -> list[dict]:
    """Блюда из каталогов завтраков, обедов, ужинов, перекусов и аэрогриля."""
    dishes = []
    for section, block in (document.get("meal_catalogs") or {}).items():
        for item in block.get("items") or []:
            name = " ".join(str(item.get("name") or "").split())
            if not name:
                continue
            ingredients = item.get("ingredients") or []
            grams = _ingredient_grams(ingredients)
            amount = "1 порция" if grams <= 0 else f"1 порция · {grams:g} г"
            dishes.append(_dish(f"{section}:{item.get('id')}:{name_key(name)}", section, name, item.get("nutrition") or {}, ingredients, amount, grams))
    return dishes


def _weekly_dishes(document: dict, known: set[str]) -> list[dict]:
    """Блюда недельного плана, которых нет в каталогах."""
    dishes = []
    for day in document.get("weekly_plan") or []:
        for meal in day.get("meals") or []:
            name = " ".join(str(meal.get("dish_name") or "").split())
            key = name_key(name)
            if not name or key in known:
                continue
            known.add(key)
            ingredients = meal.get("ingredients") or []
            grams = _ingredient_grams(ingredients)
            amount = "1 порция" if grams <= 0 else f"1 порция · {grams:g} г"
            slot = meal.get("slot") or "weekly"
            dishes.append(_dish(f"weekly:{day.get('day_id')}:{slot}:{key}", "weekly", name, meal.get("nutrition") or {}, ingredients, amount, grams))
    return dishes


def _sauce_dishes(document: dict) -> list[dict]:
    """Соусы как порция 100 г: в файле у них калории на 100 г."""
    dishes = []
    for item in (document.get("sauces") or {}).get("items") or []:
        name = " ".join(str(item.get("name") or "").split())
        if not name:
            continue
        calories = _number(item.get("kcal_per_100g"))
        dishes.append(_dish(f"sauces:{item.get('id')}:{name_key(name)}", "sauces", name, {"calories_kcal": calories}, item.get("ingredients") or [], "100 г", 100))
    return dishes


def _remember_product(products: dict, name: str, amount_text: str, grams: float, calories: float | None) -> None:
    """Кладёт продукт в набор. Порция и калории из таблицы замен важнее случайной граммовки из рецепта."""
    clean = " ".join(name.split())
    key = name_key(clean)
    if not key:
        return
    current = products.get(key)
    if current is None:
        products[key] = {
            "key": key,
            "name": clean[:1].upper() + clean[1:],
            "entry_type": _drink(clean),
            "amount_text": amount_text,
            "grams_est": grams,
            "calories": calories or 0,
            "calories_dev": round((calories or 0) * 0.05, 1),
            "protein": 0,
            "fat": 0,
            "carbs": 0,
            "fiber": 0,
            "water_ml": None,
            "calories_known": calories is not None,
            "uses": 0,
            "last_date": "",
        }
        return
    if calories is not None and not current["calories_known"]:
        current.update({
            "amount_text": amount_text or current["amount_text"],
            "grams_est": grams or current["grams_est"],
            "calories": calories,
            "calories_dev": round(calories * 0.05, 1),
            "calories_known": True,
        })
    elif not current["amount_text"] and amount_text:
        current["amount_text"] = amount_text
        current["grams_est"] = grams


def _substitution_products(document: dict, products: dict) -> None:
    """Продукты из таблицы замен: у группы указаны порция и калории."""
    for category in (document.get("product_substitutions") or {}).get("categories") or []:
        calories = category.get("kcal_per_portion")
        items = list(category.get("items") or [])
        subgroups = category.get("subgroups") or {}
        items.extend(subgroups.get("low_calorie_1_to_1") or [])
        for item in items:
            name = str(item.get("name") or "")
            portion, grams = _portion(str(item.get("portion") or ""))
            known = float(calories) if isinstance(calories, (int, float)) else None
            _remember_product(products, name, portion, grams, known)
        for item in subgroups.get("higher_calorie_count_separately") or []:
            name = str(item.get("name") or "")
            portion, grams = _portion(str(item.get("portion") or ""))
            _remember_product(products, name, portion, grams, None)


def _ingredient_products(dishes: list[dict], products: dict) -> None:
    """Продукты из состава блюд. Калории порции блюда на отдельный продукт не раскладываются."""
    for dish in dishes:
        for item in dish.get("ingredients") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            amount = item.get("amount")
            unit = item.get("unit") or ""
            if not isinstance(amount, (int, float)):
                continue
            grams = float(amount) if unit in ("г", "мл") else 0.0
            amount_text = f"{amount:g} {unit}".strip()
            _remember_product(products, name, amount_text, grams, None)


def _beverage_products(document: dict, products: dict) -> None:
    """Напитки из справки перекусов: у них калории указаны прямо."""
    snacks = (document.get("meal_catalogs") or {}).get("snacks") or {}
    for item in snacks.get("beverages_reference") or []:
        name = " ".join(str(item.get("name") or "").split())
        composition = str(item.get("composition") or item.get("note") or "")
        calories = item.get("calories_kcal")
        known = float(calories) if isinstance(calories, (int, float)) else None
        _remember_product(products, name, composition, 0, known)
        if name_key(name) in products:
            products[name_key(name)]["entry_type"] = "drink"


def parse_plan(document: dict) -> dict:
    """Блюда и продукты из документа плана. Битый файл даёт пустые списки."""
    if not isinstance(document, dict):
        return {"dishes": [], "products": []}
    dishes = _catalog_dishes(document)
    known = {name_key(dish["name"]) for dish in dishes}
    dishes.extend(_weekly_dishes(document, known))
    dishes.extend(_sauce_dishes(document))
    _label_duplicates(dishes)
    products: dict[str, dict] = {}
    _substitution_products(document, products)
    _ingredient_products(dishes, products)
    _beverage_products(document, products)
    for dish in dishes:
        dish.pop("ingredients", None)
    dishes.sort(key=lambda dish: (SECTION_ORDER.index(dish["section"]) if dish["section"] in SECTION_ORDER else 99, dish["name"]))
    return {"dishes": dishes, "products": sorted(products.values(), key=lambda item: item["name"])}


def load_plan(path: Path | None = None) -> dict:
    """Читает файл плана. Если файл на диске изменился, список перечитывается без перезапуска."""
    global _cache, _mtime
    target = path or PLAN_PATH
    try:
        mtime = target.stat().st_mtime
    except OSError:
        return {"dishes": [], "products": []}
    if path is None and _cache is not None and _mtime == mtime:
        return _cache
    try:
        document = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        parsed = {"dishes": [], "products": []}
    else:
        parsed = parse_plan(document)
    if path is None:
        _cache = parsed
        _mtime = mtime
    return parsed


def dishes() -> list[dict]:
    """Блюда текущего файла плана."""
    return load_plan()["dishes"]


def products() -> list[dict]:
    """Продукты текущего файла плана."""
    return load_plan()["products"]


def dish_by_id(dish_id: int) -> dict | None:
    """Блюдо плана по отрицательному id."""
    return next((dish for dish in dishes() if dish["id"] == dish_id), None)


async def hidden_keys(session) -> set[str]:
    """Ключи блюд плана, которые убрали из меню."""
    from sqlalchemy import select

    from app.db.models import HiddenDefault

    return set(await session.scalars(select(HiddenDefault.key)))


async def visible_dishes(session) -> list[dict]:
    """Блюда файла плана, которые ещё видны: не скрыты и не перекрыты своим блюдом с тем же названием."""
    from app.services.repository import all_dishes

    hidden = await hidden_keys(session)
    saved = {name_key(row.name) for row in await all_dishes(session)}
    return [dish for dish in dishes() if dish["key"] not in hidden and name_key(dish["name"]) not in saved]


async def hide_dish(session, key: str) -> None:
    """Запоминает, что блюдо плана убрали или заменили своим."""
    from app.db.models import HiddenDefault

    if await session.get(HiddenDefault, key) is None:
        session.add(HiddenDefault(key=key))
