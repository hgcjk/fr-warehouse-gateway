"""French business days, including Easter-based holidays and year boundaries."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.tracking.business_days import (
    business_days_between,
    french_holidays,
    is_business_day,
)

PARIS = ZoneInfo("Europe/Paris")


def paris_datetime(year: int, month: int, day: int, hour: int = 9) -> datetime:
    return datetime(year, month, day, hour, tzinfo=PARIS)


def test_2026_public_holidays():
    assert french_holidays(2026) == {
        date(2026, 1, 1),
        date(2026, 4, 6),  # Easter Monday (Easter is 5 April 2026)
        date(2026, 5, 1),
        date(2026, 5, 8),
        date(2026, 5, 14),  # Ascension Day
        date(2026, 5, 25),  # Whit Monday
        date(2026, 7, 14),
        date(2026, 8, 15),
        date(2026, 11, 1),
        date(2026, 11, 11),
        date(2026, 12, 25),
    }
    assert len(french_holidays(2026)) == 11


def test_2027_easter_holidays():
    easter_holidays = french_holidays(2027)
    assert date(2027, 3, 29) in easter_holidays  # Easter Monday (Easter is 28 March 2027)
    assert date(2027, 5, 6) in easter_holidays  # Ascension Day
    assert date(2027, 5, 17) in easter_holidays  # Whit Monday
    assert len(easter_holidays) == 11


def test_is_business_day_excludes_weekends_and_holidays():
    assert is_business_day(date(2026, 12, 24)) is True
    assert is_business_day(date(2026, 12, 25)) is False
    assert is_business_day(date(2026, 12, 26)) is False
    assert is_business_day(date(2026, 12, 28)) is True


def test_friday_evening_to_monday_counts_one_business_day():
    assert business_days_between(
        paris_datetime(2026, 12, 18, 18), paris_datetime(2026, 12, 21, 9)
    ) == 1


def test_christmas_week_counts_only_the_open_day():
    # 24 Dec 2026 is a Thursday; 25 Dec is a holiday, 26-27 are the weekend.
    assert business_days_between(
        paris_datetime(2026, 12, 24, 10), paris_datetime(2026, 12, 28, 10)
    ) == 1


def test_may_day_weekend_counts_only_monday():
    # 1 May 2026 is a Friday holiday; 2-3 May are the weekend.
    assert business_days_between(
        paris_datetime(2026, 4, 30, 10), paris_datetime(2026, 5, 4, 10)
    ) == 1


def test_end_at_or_before_start_is_zero():
    start = paris_datetime(2026, 12, 21, 10)
    assert business_days_between(start, start) == 0
    assert business_days_between(start, paris_datetime(2026, 12, 20, 10)) == 0


def test_naive_datetimes_are_read_as_paris_local_time():
    assert business_days_between(
        datetime(2026, 12, 18, 18), datetime(2026, 12, 21, 9)
    ) == 1
