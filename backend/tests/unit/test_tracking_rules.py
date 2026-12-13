"""Exception rules: stale (business days), delivery failure and return."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.tracking.rules import AlertType, ShipmentSnapshot, evaluate

PARIS = ZoneInfo("Europe/Paris")


def paris(year: int, month: int, day: int, hour: int = 10) -> datetime:
    return datetime(year, month, day, hour, tzinfo=PARIS)


def snapshot(
    *,
    tracking_status: str | None = "in_transit",
    last_event_at: datetime | None = None,
    last_event_label: str = "Votre colis est en cours d'acheminement.",
    created_at: datetime | None = None,
) -> ShipmentSnapshot:
    return ShipmentSnapshot(
        shipment_id=1,
        tracking_status=tracking_status,
        last_event_at=last_event_at,
        last_event_label=last_event_label,
        created_at=created_at or paris(2026, 12, 18, 18),
    )


@pytest.mark.parametrize(
    ("last_event_at", "now", "stale_business_days", "expected"),
    [
        # Friday 18:00 -> Wednesday 10:00 counts Mon/Tue/Wed (3), not > 3.
        (paris(2026, 12, 18, 18), paris(2026, 12, 23, 10), 3, None),
        # Thursday adds the fourth business day, so the stale alert opens.
        (paris(2026, 12, 18, 18), paris(2026, 12, 24, 10), 3, "已 4 个工作日"),
        # Two business days (Tue, Wed) stay below a threshold of 2.
        (paris(2026, 12, 21, 10), paris(2026, 12, 23, 10), 2, None),
        (paris(2026, 12, 21, 10), paris(2026, 12, 24, 10), 2, "已 3 个工作日"),
    ],
)
def test_stale_uses_business_days(last_event_at, now, stale_business_days, expected):
    result = evaluate(
        snapshot(last_event_at=last_event_at),
        now,
        stale_business_days=stale_business_days,
    )

    if expected is None:
        assert result[AlertType.STALE] is None
    else:
        detail = result[AlertType.STALE]
        assert detail is not None
        assert detail.startswith(expected)
        assert "Votre colis est en cours d'acheminement." in detail


def test_christmas_holiday_is_not_counted():
    # 24 Dec 2026 is a Thursday; 25 Dec is a holiday and 26-27 the weekend.
    result = evaluate(
        snapshot(last_event_at=paris(2026, 12, 24, 10)),
        paris(2026, 12, 28, 10),
        stale_business_days=0,
    )

    assert result[AlertType.STALE] is not None
    assert result[AlertType.STALE].startswith("已 1 个工作日")


@pytest.mark.parametrize("status", ["delivered", "returned"])
def test_final_statuses_never_go_stale(status):
    result = evaluate(
        snapshot(tracking_status=status, last_event_at=paris(2026, 1, 5, 9)),
        paris(2026, 12, 21, 10),
        stale_business_days=3,
    )

    assert result[AlertType.STALE] is None


@pytest.mark.parametrize("status", ["delivery_failed", "exception"])
def test_delivery_failure_and_exception_open_the_same_alert(status):
    label = "Votre colis n'a pas pu être livré."
    result = evaluate(
        snapshot(
            tracking_status=status,
            last_event_at=paris(2026, 12, 21, 9),
            last_event_label=label,
            created_at=paris(2026, 12, 21, 9),
        ),
        paris(2026, 12, 21, 10),
        stale_business_days=3,
    )

    assert result[AlertType.DELIVERY_FAILED] == f"派送失败：{label}"
    assert result[AlertType.RETURNED] is None


@pytest.mark.parametrize("status", ["returning", "returned"])
def test_returning_and_returned_open_the_return_alert(status):
    result = evaluate(
        snapshot(
            tracking_status=status,
            last_event_at=paris(2026, 12, 21, 9),
            last_event_label="Votre colis est en cours de retour.",
            created_at=paris(2026, 12, 21, 9),
        ),
        paris(2026, 12, 21, 10),
        stale_business_days=3,
    )

    assert result[AlertType.RETURNED] == "包裹退回寄件人"
    assert result[AlertType.DELIVERY_FAILED] is None


def test_stale_falls_back_to_created_at_without_events():
    result = evaluate(
        snapshot(
            tracking_status=None,
            last_event_at=None,
            last_event_label="",
            created_at=paris(2026, 12, 18, 18),
        ),
        paris(2026, 12, 24, 10),
        stale_business_days=3,
    )

    assert result[AlertType.STALE] == "已 4 个工作日没有新轨迹（最后：暂无轨迹）"


def test_recent_created_at_without_events_is_not_stale():
    result = evaluate(
        snapshot(tracking_status=None, last_event_at=None, created_at=paris(2026, 12, 21, 9)),
        paris(2026, 12, 21, 10),
        stale_business_days=3,
    )

    assert result[AlertType.STALE] is None
