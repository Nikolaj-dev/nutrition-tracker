"""Демо-данные тестового режима: месяц журнала, вода, вес и несколько блюд меню."""

import asyncio
import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import delete, func, select, text

from app.core.timeutil import ZONE, iso_seconds, now_tz, today_in_zone
from app.db.base import Base
from app.db.models import ChatMessage, Dish, HiddenDefault, NutritionEntry, SyncLog, UserSettings, WaterLog, WeightLog
from app.db.session import DEV_SCHEMA, SessionLocal, dev_engine
from app.schemas.nutrition import EntryIn
from app.services import norms
from app.services.ids import allocate_entry_id
from app.services.repository import default_settings, forget_calorie_totals, upsert_entry

SEED_DAYS = 30


@dataclass(frozen=True)
class Food:
    """Одно блюдо из демо-набора. Из него собираются записи тестового журнала."""

    name: str
    amount: str
    grams: float
    calories: float
    protein: float
    fat: float
    carbs: float
    fiber: float = 0
    entry_type: str = "food"

    @property
    def deviation(self) -> float:
        """Погрешность калорий демо-порции: десятая часть, чтобы в журнале была видна вилка."""
        return round(self.calories * 0.1)


BREAKFASTS = [
    Food("Овсянка на молоке с бананом", "1 тарелка", 300, 390, 13, 9, 63, 6),
    Food("Омлет из 3 яиц с сыром", "1 порция", 220, 420, 28, 32, 4),
    Food("Творог 5% с ягодами", "200 г + горсть", 260, 290, 34, 10, 16, 3),
    Food("Сырники со сметаной", "4 шт", 250, 520, 30, 24, 44, 1),
]
LUNCHES = [
    Food("Гречка с куриной грудкой", "1 тарелка", 350, 520, 45, 10, 58, 6),
    Food("Борщ со сметаной", "1 тарелка", 400, 310, 12, 14, 30, 5),
    Food("Плов с говядиной", "1 тарелка", 350, 640, 26, 24, 78, 3),
    Food("Паста болоньезе", "1 тарелка", 380, 690, 32, 24, 84, 5),
    Food("Рис с лососем и овощами", "1 порция", 360, 580, 36, 18, 64, 4),
]
SNACKS = [
    Food("Яблоко", "1 шт", 180, 85, 0.5, 0.4, 20, 4),
    Food("Протеиновый батончик", "1 шт", 60, 210, 20, 7, 18, 3),
    Food("Орехи миндаль", "горсть", 30, 180, 6, 15, 6, 4),
    Food("Шоколад молочный", "1/4 плитки", 25, 135, 2, 8, 14, 1),
    Food("Банан", "1 шт", 150, 135, 1.6, 0.5, 31, 3),
]
DINNERS = [
    Food("Салат с тунцом", "1 миска", 280, 340, 30, 18, 12, 5),
    Food("Куриные котлеты с овощами", "2 шт + гарнир", 330, 450, 36, 20, 28, 6),
    Food("Шаурма с курицей", "1 шт", 380, 760, 34, 36, 72, 4),
    Food("Запечённая рыба с картофелем", "1 порция", 350, 480, 34, 14, 50, 5),
    Food("Пицца пепперони", "3 куска", 330, 890, 36, 40, 94, 4),
]
TREATS = [
    Food("Торт Наполеон", "1 кусок", 150, 470, 6, 28, 48, 1),
    Food("Мороженое пломбир", "1 стаканчик", 100, 260, 4, 15, 26),
    Food("Чипсы", "1/2 пачки", 70, 380, 4, 24, 36, 3),
    Food("Бургер с картофелем фри", "1 комбо", 380, 980, 32, 48, 104, 6),
]
DRINKS = [
    Food("Кофе с молоком", "300 мл", 300, 90, 5, 4, 8, entry_type="drink"),
    Food("Чай без сахара", "400 мл", 400, 2, 0, 0, 0.4, entry_type="drink"),
    Food("Кефир 2,5%", "250 мл", 250, 128, 7, 6, 10, entry_type="drink"),
    Food("Апельсиновый сок", "250 мл", 250, 112, 2, 0.5, 26, entry_type="drink"),
    Food("Молоко 3,2%", "200 мл", 200, 118, 6, 6.4, 9.4, entry_type="drink"),
]
DISHES = [BREAKFASTS[0], LUNCHES[0], SNACKS[1], DRINKS[0]]

_ready = False
_lock = asyncio.Lock()


def _at(day: date, hour: int, minute: int) -> datetime:
    """Собирает время записи в часовом поясе приложения."""
    return datetime.combine(day, time(hour, minute), tzinfo=ZONE)


def _entry_raw(food: Food, recorded: datetime, taken: set[str]) -> dict:
    """Превращает демо-блюдо в запись журнала и выдаёт ей свободный идентификатор."""
    entry_id = allocate_entry_id(recorded, taken)
    taken.add(entry_id)
    return {
        "id": entry_id,
        "recorded_at": iso_seconds(recorded),
        "consumed_date": recorded.date().isoformat(),
        "entry_type": food.entry_type,
        "item_name": food.name,
        "amount_text": food.amount,
        "grams_est": food.grams,
        "calories": food.calories,
        "calories_dev": food.deviation,
        "protein": food.protein,
        "fat": food.fat,
        "carbs": food.carbs,
        "fiber": food.fiber,
    }


def build_seed(today: date, rng: random.Random) -> dict:
    """Строит месяц разных дней, заканчивая сегодня. Сегодняшний день неполный, вес постепенно снижается."""
    entries: list[dict] = []
    water: dict[date, int] = {}
    weights: dict[date, float] = {}
    taken: set[str] = set()
    weight = 96.6
    for offset in range(SEED_DAYS - 1, -1, -1):
        day = today - timedelta(days=offset)
        is_today = offset == 0
        meals = [
            (rng.choice(BREAKFASTS), _at(day, 8, rng.randint(0, 50))),
            (rng.choice(LUNCHES), _at(day, 13, rng.randint(0, 50))),
        ]
        if not is_today:
            if rng.random() < 0.85:
                meals.append((rng.choice(SNACKS), _at(day, 16, rng.randint(0, 50))))
            meals.append((rng.choice(DINNERS), _at(day, 19, rng.randint(0, 50))))
            if rng.random() < 0.3:
                meals.append((rng.choice(TREATS), _at(day, 21, rng.randint(0, 50))))
            elif rng.random() < 0.3:
                meals.append((rng.choice(SNACKS), _at(day, 21, rng.randint(0, 50))))
        drink_count = 1 if is_today else rng.randint(1, 3)
        for index in range(drink_count):
            meals.append((rng.choice(DRINKS), _at(day, 9 + index * 4, rng.randint(0, 55))))
        for food, recorded in sorted(meals, key=lambda item: item[1]):
            entries.append(_entry_raw(food, recorded, taken))
        water[day] = rng.choice([0, 500, 750, 1000, 1250, 1500]) if not is_today else 500
        weight -= rng.uniform(0.02, 0.12)
        if offset % 3 == 0 or rng.random() < 0.2:
            weights[day] = round(weight + rng.uniform(-0.3, 0.3), 1)
    return {"entries": entries, "water": water, "weights": weights}


async def _create_schema() -> None:
    """Создаёт схему тестовых данных, если её ещё нет."""
    async with dev_engine.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{DEV_SCHEMA}"'))
        await connection.run_sync(Base.metadata.create_all)


async def reseed() -> int:
    """Стирает тестовую схему и заново наполняет её тем же детерминированным набором."""
    seed = build_seed(today_in_zone(), random.Random(42))
    now = now_tz()
    async with SessionLocal() as session:
        for model in (NutritionEntry, WaterLog, WeightLog, Dish, HiddenDefault, SyncLog, ChatMessage, UserSettings):
            await session.execute(delete(model))
        settings = default_settings()
        session.add(settings)
        for raw in seed["entries"]:
            await upsert_entry(session, EntryIn.model_validate(raw), raw)
        for day, extra in seed["water"].items():
            if extra:
                session.add(WaterLog(day=day, extra_ml=extra, updated_at=now))
        for day, kg in seed["weights"].items():
            session.add(WeightLog(day=day, weight_kg=kg, updated_at=now))
        if seed["weights"]:
            settings.current_weight_kg = seed["weights"][max(seed["weights"])]
        norms.apply(settings, today_in_zone())
        for food in DISHES:
            session.add(
                Dish(
                    name=food.name,
                    entry_type=food.entry_type,
                    amount_text=food.amount,
                    grams_est=food.grams,
                    calories=food.calories,
                    calories_dev=food.deviation,
                    protein=food.protein,
                    fat=food.fat,
                    carbs=food.carbs,
                    fiber=food.fiber,
                    created_at=now,
                )
            )
        await session.commit()
    forget_calorie_totals()
    return len(seed["entries"])


async def ensure_dev_data() -> None:
    """Готовит тестовые данные. Вызывать только когда включена тестовая схема."""
    global _ready
    if _ready:
        return
    async with _lock:
        if _ready:
            return
        await _create_schema()
        async with SessionLocal() as session:
            empty = not await session.scalar(select(func.count()).select_from(NutritionEntry))
        if empty:
            await reseed()
        _ready = True
