"""Business-day arithmetic without third-party holiday libraries.

French mainland public holidays (11 of them) are computed locally: fixed dates,
Easter Monday, Ascension Day and Whit Monday. Easter uses the anonymous Gregorian
algorithm (Meeus/Jones/Butcher).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

PARIS_TZ = "Europe/Paris"


def _easter(year: int) -> date:
    """Gregorian Easter Sunday for ``year`` (Meeus/Jones/Butcher algorithm)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


@lru_cache
def french_holidays(year: int) -> set[date]:
    """The 11 French mainland public holidays of ``year``."""
    easter = _easter(year)
    return {
        date(year, 1, 1),  # New Year's Day
        easter + timedelta(days=1),  # Easter Monday
        date(year, 5, 1),  # Labour Day
        date(year, 5, 8),  # Victory in Europe Day
        easter + timedelta(days=39),  # Ascension Day
        easter + timedelta(days=50),  # Whit Monday
        date(year, 7, 14),  # Bastille Day
        date(year, 8, 15),  # Assumption Day
        date(year, 11, 1),  # All Saints' Day
        date(year, 11, 11),  # Armistice Day
        date(year, 12, 25),  # Christmas Day
    }


def is_business_day(d: date) -> bool:
    """Monday-Friday, excluding French public holidays."""
    return d.weekday() < 5 and d not in french_holidays(d.year)


def _in_paris(value: datetime, zone: ZoneInfo) -> datetime:
    """Interpret a naive datetime as Paris local time and convert aware ones."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=zone)
    return value.astimezone(zone)


def business_days_between(start: datetime, end: datetime, tz: str = PARIS_TZ) -> int:
    """Business days after ``start`` through ``end`` (inclusive), in Paris local dates.

    ``end <= start`` returns 0. The start date itself is never counted, so a
    request sent Friday evening and judged on Monday counts Monday only.
    """
    zone = ZoneInfo(tz)
    start_local = _in_paris(start, zone)
    end_local = _in_paris(end, zone)
    if end_local <= start_local:
        return 0

    current = start_local.date() + timedelta(days=1)
    last = end_local.date()
    days = 0
    while current <= last:
        if is_business_day(current):
            days += 1
        current += timedelta(days=1)
    return days
