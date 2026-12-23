"""Время приложения, недельные папки бэкапа и короткое округление чисел.

Все дни считаются в Asia/Qyzylorda. Неделя бэкапа начинается в четверг 17 декабря 2026 и идёт до среды.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Asia/Qyzylorda")
WEEK_EPOCH = date(2026, 12, 17)
KCAL_PER_KG_FAT = 7700


def now_tz() -> datetime:
    """Текущее время в поясе приложения."""
    return datetime.now(ZONE)


def as_zone(value: datetime) -> datetime:
    """Время без пояса считается местным; время с поясом переводится в пояс приложения."""
    if value.tzinfo is None:
        return value.replace(tzinfo=ZONE)
    return value.astimezone(ZONE)


def today_in_zone() -> date:
    """Сегодняшняя дата в поясе приложения. От неё считаются журнал, стрик и нормы."""
    return now_tz().date()


def week_start(day: date) -> date:
    """Четверг недели, к которой относится день. Нужен, чтобы сложить зеркала одной недели в одну папку."""
    days_from_epoch = (day - WEEK_EPOCH).days
    return WEEK_EPOCH + timedelta(days=(days_from_epoch // 7) * 7)


def week_cluster(day: date) -> str:
    """Имя недельной папки бэкапа: четверг_to_среда."""
    start = week_start(day)
    end = start + timedelta(days=6)
    return f"{start.isoformat()}_to_{end.isoformat()}"


def month_cluster(day: date) -> str:
    """Месяц недели, а не календарный месяц дня: неделя на стыке месяцев относится к месяцу четверга."""
    return week_start(day).strftime("%Y-%m")


def cron_hours(interval: int) -> str:
    """Часы плановой пересборки зеркал. Неверный интервал заменяется на 8 часов."""
    step = interval if 1 <= interval <= 23 else 8
    return ",".join(str(hour) for hour in range(0, 24, step))


def iso_seconds(value: datetime) -> str:
    """Время для JSON и API, с поясом и без долей секунды."""
    return as_zone(value).isoformat(timespec="seconds")


def num(value: float) -> int | float:
    """Число для ответа API: два знака, а целое без дробной части."""
    rounded = round(float(value), 2)
    if rounded.is_integer():
        return int(rounded)
    return rounded
