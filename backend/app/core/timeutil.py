from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Asia/Qyzylorda")
WEEK_EPOCH = date(2026, 12, 17)
KCAL_PER_KG_FAT = 7700


def now_tz() -> datetime:
    return datetime.now(ZONE)


def as_zone(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=ZONE)
    return value.astimezone(ZONE)


def today_in_zone() -> date:
    return now_tz().date()


def week_start(day: date) -> date:
    delta_days = (day - WEEK_EPOCH).days
    return WEEK_EPOCH + timedelta(days=(delta_days // 7) * 7)


def week_cluster(day: date) -> str:
    start = week_start(day)
    end = start + timedelta(days=6)
    return f"{start.isoformat()}_to_{end.isoformat()}"


def month_cluster(day: date) -> str:
    return week_start(day).strftime("%Y-%m")


def cron_hours(interval: int) -> str:
    step = interval if 1 <= interval <= 23 else 8
    return ",".join(str(hour) for hour in range(0, 24, step))


def iso_seconds(value: datetime) -> str:
    return as_zone(value).isoformat(timespec="seconds")


def num(value: float) -> int | float:
    rounded = round(float(value), 2)
    if rounded.is_integer():
        return int(rounded)
    return rounded
