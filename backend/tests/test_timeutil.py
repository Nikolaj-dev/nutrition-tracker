"""Проверки часового пояса, недель бэкапа и расписания."""

from datetime import date, datetime

from app.core.timeutil import ZONE, cron_hours, month_cluster, week_cluster, week_start


def test_epoch_week_stays_inside_december():
    """Первая неделя цикла остаётся в декабре."""
    assert week_start(date(2026, 12, 17)) == date(2026, 12, 17)
    assert week_cluster(date(2026, 12, 23)) == "2026-12-17_to_2026-12-23"
    assert month_cluster(date(2026, 12, 23)) == "2026-12"


def test_next_week_and_previous_day():
    """Соседние дни попадают в нужные недели."""
    assert week_cluster(date(2026, 12, 24)) == "2026-12-24_to_2026-12-30"
    assert week_cluster(date(2026, 12, 16)) == "2026-12-10_to_2026-12-16"
    assert month_cluster(date(2026, 12, 16)) == "2026-12"


def test_week_crossing_new_year_uses_start_month():
    """Неделя через Новый год относится к месяцу своего начала."""
    assert week_cluster(date(2026, 12, 31)) == "2026-12-31_to_2027-01-06"
    assert week_cluster(date(2027, 1, 6)) == "2026-12-31_to_2027-01-06"
    assert month_cluster(date(2027, 1, 1)) == "2026-12"
    assert month_cluster(date(2027, 1, 7)) == "2027-01"


def test_default_schedule_is_eight_hours():
    """Бэкап по умолчанию ставится каждые 8 часов."""
    assert cron_hours(8) == "0,8,16"
    assert cron_hours(0) == "0,8,16"


def test_zone_is_plus_five():
    """Пояс приложения — UTC+5."""
    moment = datetime(2026, 12, 17, 0, 17, 5, tzinfo=ZONE)
    assert moment.utcoffset().total_seconds() == 5 * 3600
