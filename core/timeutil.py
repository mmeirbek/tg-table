from datetime import date, datetime, timedelta

from core.config import get_settings


def now() -> datetime:
    return datetime.now(get_settings().tz)


def today() -> date:
    return now().date()


def week_bounds(day: date) -> tuple[date, date]:
    """Monday..Saturday of the school week shown for `day`; on Sunday that is the coming week."""
    if day.weekday() == 6:
        day = day + timedelta(days=1)
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=5)
