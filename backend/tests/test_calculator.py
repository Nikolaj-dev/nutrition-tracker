from datetime import date, datetime
from types import SimpleNamespace

from app.core.timeutil import ZONE
from app.services.backup import build_daily_backup, dump_backup
from app.services.calculator import build_history, summarize, zone_for
from app.services.ids import allocate_entry_id, id_prefix_pattern


def milk():
    return SimpleNamespace(
        id="2026-12-17_00-17-05_1",
        recorded_at=datetime(2026, 12, 17, 0, 17, 5, tzinfo=ZONE),
        consumed_date=date(2026, 12, 17),
        entry_type="drink",
        item_name="Молоко 6%",
        amount_text="~50 мл",
        grams_est=50,
        calories=42,
        protein=1.4,
        fat=3,
        carbs=2.4,
    )


def settings():
    return SimpleNamespace(daily_calorie_target=2100, maintenance_calories=2650, daily_water_target_ml=2500)


def test_summary_matches_spec_example():
    summary = summarize([milk()], 2100, 2650)
    assert summary["total_calories"] == 42
    assert summary["total_protein"] == 1.4
    assert summary["total_liquid_ml"] == 50
    assert summary["deficit_vs_target"] == 2058
    assert summary["deficit_vs_maintenance"] == 2608


def test_food_is_not_counted_as_liquid():
    food = milk()
    food.entry_type = "food"
    summary = summarize([food], 2100, 2650)
    assert summary["total_liquid_ml"] == 0
    assert summary["total_calories"] == 42


def test_zone_thresholds():
    assert zone_for(1700, 2100) == "deficit"
    assert zone_for(1785, 2100) == "deficit"
    assert zone_for(1786, 2100) == "warning"
    assert zone_for(2100, 2100) == "warning"
    assert zone_for(2101, 2100) == "over"


def test_daily_backup_shape():
    payload = build_daily_backup(
        date(2026, 12, 17),
        [milk()],
        settings(),
        datetime(2026, 12, 17, 16, 0, 2, tzinfo=ZONE),
    )
    assert payload["backup_version"] == "1.0"
    assert payload["generated_at"] == "2026-12-17T16:00:02+05:00"
    assert payload["week_cluster"] == "2026-12-17_to_2026-12-23"
    assert payload["targets"]["daily_calorie_target"] == 2100
    assert payload["entries"][0]["item_name"] == "Молоко 6%"
    dumped = dump_backup(payload)
    assert "Молоко 6%" in dumped
    assert "\\u" not in dumped


def test_history_ignores_empty_days_in_aggregates():
    history = build_history(
        date(2026, 12, 11),
        7,
        {date(2026, 12, 17): [milk()]},
        2100,
        2500,
    )
    assert history["logged_days"] == 1
    assert history["average_calories"] == 42
    assert history["cumulative_deficit_kcal"] == 2058
    assert history["green_days_percent"] == 100
    assert len(history["points"]) == 7
    assert history["points"][-1]["calories"] == 42


def test_like_pattern_escapes_underscores():
    assert id_prefix_pattern("2026-12-17_09-15-00") == "2026-12-17\\_09-15-00%"


def test_entry_id_gets_suffix_on_collision():
    moment = datetime(2026, 12, 17, 9, 15, tzinfo=ZONE)
    assert allocate_entry_id(moment, set()) == "2026-12-17_09-15-00"
    assert allocate_entry_id(moment, {"2026-12-17_09-15-00"}) == "2026-12-17_09-15-00_2"
