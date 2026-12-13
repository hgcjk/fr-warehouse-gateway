"""Polling cadence: never polled, urgent statuses, normal statuses and final ones."""

from datetime import UTC, datetime, timedelta

import pytest

from app.tracking.poller import due_for_poll

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("status", "ago", "expected"),
    [
        (None, None, True),
        ("in_transit", None, True),
        ("in_transit", timedelta(hours=2, minutes=59), False),
        ("in_transit", timedelta(hours=3), True),
        ("label_created", timedelta(hours=1), False),
        ("customs", timedelta(hours=1), False),
        ("out_for_delivery", timedelta(minutes=59), False),
        ("out_for_delivery", timedelta(hours=1), True),
        ("awaiting_pickup", timedelta(minutes=30), False),
        ("awaiting_pickup", timedelta(hours=1), True),
        ("delivery_failed", timedelta(minutes=30), False),
        ("delivery_failed", timedelta(hours=1), True),
        ("exception", timedelta(minutes=30), False),
        ("exception", timedelta(hours=1), True),
        ("delivered", timedelta(days=30), False),
        ("delivered", None, False),
        ("returned", timedelta(days=30), False),
        ("returned", None, False),
    ],
)
def test_due_for_poll(status, ago, expected):
    last_polled = None if ago is None else NOW - ago
    assert due_for_poll(status, last_polled, NOW) is expected


def test_naive_last_polled_is_treated_as_utc():
    last_polled = (NOW - timedelta(hours=4)).replace(tzinfo=None)
    assert due_for_poll("in_transit", last_polled, NOW) is True
