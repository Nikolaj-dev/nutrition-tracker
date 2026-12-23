"""Проверки расчёта дня, коридора нормы, стрика и сводки аналитики."""

from datetime import date, datetime
from types import SimpleNamespace

from app.core.timeutil import ZONE
from app.schemas.nutrition import default_water
from app.services.backup import build_daily_backup
from app.services.calculator import best_streak, build_history, in_norm, streak_until, summarize, zone_for
from app.services.ids import allocate_entry_id, id_prefix_pattern
from app.services.mirror import parse_mirror


def milk():
    """Пример молока из спецификации: 42 ккал, ниже коридора."""
    return SimpleNamespace(
        id="2026-12-17_00-17-05_1",
        recorded_at=datetime(2026, 12, 17, 0, 17, 5, tzinfo=ZONE),
        consumed_date=date(2026, 12, 17),
        entry_type="drink",
        item_name="Молоко 6%",
        amount_text="~50 мл",
        grams_est=50,
        calories=42,
        calories_dev=5,
        protein=1.4,
        fat=3,
        carbs=2.4,
        fiber=0,
        water_ml=44,
    )


def settings():
    """Нормы для проверок аналитики."""
    return SimpleNamespace(
        daily_calorie_target=2100,
        calorie_corridor_min=1900,
        maintenance_calories=2650,
        daily_water_target_ml=2500,
        protein_target_g=130,
        fat_target_g=65,
        carbs_target_g=210,
        fiber_target_g=30,
    )


def test_summary_matches_spec_example():
    """Итог дня совпадает с примером из спецификации."""
    summary = summarize([milk()], 2100, 2650)
    assert summary["total_calories"] == 42
    assert summary["total_calories_dev"] == 5
    assert summary["total_protein"] == 1.4
    assert summary["total_liquid_ml"] == 44
    assert summary["deficit_vs_target"] == 2058
    assert summary["deficit_vs_maintenance"] == 2608


def test_manual_water_adds_to_drinks():
    """Вода, налитая вручную, добавляется к жидкости из записей."""
    summary = summarize([milk()], 2100, 2650, water_extra_ml=600)
    assert summary["drinks_ml"] == 44
    assert summary["water_extra_ml"] == 600
    assert summary["total_liquid_ml"] == 644


def test_drinks_without_an_estimate_count_volume_minus_dry_matter():
    """Без оценки воды напиток считается как объём минус сухие вещества."""
    legacy = milk()
    del legacy.water_ml
    assert summarize([legacy], 2100, 2650)["drinks_ml"] == 43.2
    assert default_water("food", 300, 10, 5, 20, 2) == 0


def test_only_the_water_in_food_counts_as_liquid():
    """У еды в жидкость идёт только вода порции, а не весь вес."""
    food = milk()
    food.entry_type, food.water_ml = "food", 0
    soup = milk()
    soup.entry_type, soup.water_ml = "food", 270
    assert summarize([food], 2100, 2650)["total_liquid_ml"] == 0
    assert summarize([food, soup], 2100, 2650)["total_liquid_ml"] == 270
    del food.water_ml
    assert summarize([food], 2100, 2650)["total_liquid_ml"] == 0


def test_zone_thresholds():
    """Зона кольца меняется у лимита и незадолго до него."""
    assert zone_for(1700, 2100) == "deficit"
    assert zone_for(1785, 2100) == "deficit"
    assert zone_for(1786, 2100) == "warning"
    assert zone_for(2100, 2100) == "warning"
    assert zone_for(2101, 2100) == "over"


def test_norm_corridor_and_streak():
    """В коридор входит только день между нижней границей и лимитом, и из таких дней складывается стрик."""
    assert in_norm(1900, 1900, 2200)
    assert in_norm(2200, 1900, 2200)
    assert not in_norm(1899, 1900, 2200)
    assert not in_norm(2201, 1900, 2200)
    days = {
        date(2026, 12, 17): 2000,
        date(2026, 12, 18): 2100,
        date(2026, 12, 19): 2500,
        date(2026, 12, 20): 1950,
    }
    assert streak_until(days, date(2026, 12, 18), 1900, 2200) == 2
    assert streak_until(days, date(2026, 12, 20), 1900, 2200) == 1
    assert streak_until(days, date(2026, 12, 21), 1900, 2200) == 0


def test_unfinished_today_keeps_the_chain_but_overeating_breaks_it():
    """Сегодняшний недобор стрик не рвёт, а перебор лимита обрывает сразу."""
    days = {date(2026, 12, 18): 2000, date(2026, 12, 19): 2100, date(2026, 12, 20): 600}
    today = date(2026, 12, 20)
    assert streak_until(days, today, 1900, 2200, today) == 2
    assert streak_until({**days, today: 2050}, today, 1900, 2200, today) == 3
    assert streak_until({**days, today: 2600}, today, 1900, 2200, today) == 0
    assert streak_until(days, date(2026, 12, 21), 1900, 2200, date(2026, 12, 21)) == 0


def test_best_streak_survives_a_break():
    """Рекорд остаётся после того, как текущая серия оборвалась."""
    days = {date(2026, 12, d): 2000 for d in (1, 2, 3, 4, 5, 7, 8)}
    days[date(2026, 12, 6)] = 2500
    assert best_streak(days, 1900, 2200) == 5
    assert best_streak({}, 1900, 2200) == 0


def test_daily_backup_round_trip():
    """Зеркало дня собирается и снова читается без потери записей."""
    payload = build_daily_backup(
        date(2026, 12, 17),
        [milk()],
        settings(),
        datetime(2026, 12, 17, 16, 0, 2, tzinfo=ZONE),
        water_extra_ml=300,
        weight_kg=94.6,
    )
    assert payload["generated_at"] == "2026-12-17T16:00:02+05:00"
    assert payload["month_cluster"] == "2026-12"
    assert payload["week_cluster"] == "2026-12-17_to_2026-12-23"
    assert payload["targets"]["calorie_corridor_min"] == 1900
    assert payload["summary"]["total_liquid_ml"] == 344
    assert payload["entries"][0]["water_ml"] == 44
    assert payload["entries"][0]["calories_dev"] == 5
    restored = parse_mirror(date(2026, 12, 17), payload)
    assert restored["water_extra_ml"] == 300
    assert restored["weight_kg"] == 94.6
    entry, raw = restored["entries"][0]
    assert entry.id == "2026-12-17_00-17-05_1"
    assert entry.item_name == "Молоко 6%"
    assert raw["amount_text"] == "~50 мл"


def test_green_days_percent_counts_the_calorie_corridor():
    """Доля зелёных дней считает коридор, а не просто дни не выше лимита."""
    in_corridor = milk()
    in_corridor.calories = 2000
    history = build_history(
        date(2026, 12, 17),
        7,
        {date(2026, 12, 17): [in_corridor]},
        {},
        settings(),
    )
    assert history["norm_days"] == 1
    assert history["green_days_percent"] == 100


def test_history_counts_norm_days_and_ignores_empty_days_in_average():
    """Среднее аналитики не учитывает дни без записей."""
    history = build_history(
        date(2026, 12, 11),
        7,
        {date(2026, 12, 17): [milk()]},
        {date(2026, 12, 17): 200},
        settings(),
    )
    assert history["logged_days"] == 1
    assert history["average_calories"] == 42
    assert history["cumulative_deficit_kcal"] == 2058
    assert history["green_days_percent"] == 0
    assert history["norm_days"] == 0
    assert history["cumulative_dev"] == 5
    assert len(history["points"]) == 7
    assert history["points"][-1]["calories"] == 42
    assert history["points"][-1]["liquid_ml"] == 244
    assert history["points"][0]["logged"] is False


def test_like_pattern_escapes_underscores():
    """Подчёркивание в поиске id не становится шаблоном LIKE."""
    assert id_prefix_pattern("2026-12-17_09-15-00") == "2026-12-17\\_09-15-00%"


def test_entry_id_gets_suffix_on_collision():
    """Если id уже занят, следующая запись в ту же секунду получает суффикс."""
    moment = datetime(2026, 12, 17, 9, 15, tzinfo=ZONE)
    assert allocate_entry_id(moment, set()) == "2026-12-17_09-15-00"
    assert allocate_entry_id(moment, {"2026-12-17_09-15-00"}) == "2026-12-17_09-15-00_2"
