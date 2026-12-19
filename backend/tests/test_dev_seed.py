import random
from datetime import date, timedelta

from app.schemas.nutrition import EntryIn
from app.services.calculator import summarize
from app.services.dev_seed import SEED_DAYS, build_seed

TODAY = date(2026, 12, 20)


def seed():
    return build_seed(TODAY, random.Random(42))


def test_seed_covers_month_ending_today():
    days = {date.fromisoformat(raw["consumed_date"]) for raw in seed()["entries"]}
    assert min(days) == TODAY - timedelta(days=SEED_DAYS - 1)
    assert max(days) == TODAY
    assert len(days) == SEED_DAYS


def test_seed_entries_are_valid_and_unique():
    entries = seed()["entries"]
    ids = [raw["id"] for raw in entries]
    assert len(ids) == len(set(ids))
    for raw in entries:
        EntryIn.model_validate(raw)


def test_seed_is_deterministic():
    assert seed() == seed()


def test_seed_has_varied_days_and_weight_trend():
    data = seed()
    by_day: dict[str, list] = {}
    for raw in data["entries"]:
        by_day.setdefault(raw["consumed_date"], []).append(EntryIn.model_validate(raw))
    totals = [float(summarize(rows, 2200, 2650)["total_calories"]) for key, rows in by_day.items() if key != TODAY.isoformat()]
    assert any(total <= 2200 for total in totals)
    assert any(total > 2200 for total in totals)
    weights = [kg for _, kg in sorted(data["weights"].items())]
    assert len(weights) >= 8
    assert weights[-1] < weights[0]
