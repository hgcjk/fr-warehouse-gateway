"""Exception rules (first version, 3 rules): stale, delivery failure and return.

The rules only turn a shipment snapshot into "which alerts should currently be
open" and a Chinese detail. Opening / resolving / re-opening the rows is done by
:mod:`app.tracking.alerts`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.tracking.business_days import business_days_between
from app.tracking.status_map import FINAL_STATUSES

_FINAL_VALUES = {status.value for status in FINAL_STATUSES}
_DELIVERY_FAILED_STATUSES = {"delivery_failed", "exception"}
_RETURNED_STATUSES = {"returning", "returned"}


class AlertType(StrEnum):
    """The three exception kinds of the first version."""

    STALE = "stale"
    DELIVERY_FAILED = "delivery_failed"
    RETURNED = "returned"


@dataclass(frozen=True)
class ShipmentSnapshot:
    """Everything the rules need about one shipment at evaluation time."""

    shipment_id: int
    tracking_status: str | None
    last_event_at: datetime | None
    last_event_label: str
    created_at: datetime


def _stale_detail(
    snapshot: ShipmentSnapshot, now: datetime, stale_business_days: int
) -> str | None:
    if snapshot.tracking_status in _FINAL_VALUES:
        return None
    last_activity = snapshot.last_event_at or snapshot.created_at
    days = business_days_between(last_activity, now)
    if days <= stale_business_days:
        return None
    last_label = snapshot.last_event_label.strip() or "暂无轨迹"
    # Tradeoff: business days avoid a burst of false positives every Monday
    # morning, at the cost of reacting one day late around public holidays.
    return f"已 {days} 个工作日没有新轨迹（最后：{last_label}）"


def evaluate(
    snapshot: ShipmentSnapshot, now: datetime, *, stale_business_days: int
) -> dict[AlertType, str | None]:
    """Return the currently applicable detail (or ``None``) for each alert type."""
    detail: dict[AlertType, str | None] = {
        AlertType.STALE: _stale_detail(snapshot, now, stale_business_days),
        AlertType.DELIVERY_FAILED: None,
        AlertType.RETURNED: None,
    }

    if snapshot.tracking_status in _DELIVERY_FAILED_STATUSES:
        # Tradeoff: exception statuses also page the operator (false positives on
        # carrier-side delays) so a real failed delivery is never missed.
        label = snapshot.last_event_label.strip() or "未知原因"
        detail[AlertType.DELIVERY_FAILED] = f"派送失败：{label}"

    if snapshot.tracking_status in _RETURNED_STATUSES:
        # Tradeoff: "returning" alerts at the first scan, before the parcel
        # actually reaches the sender; a short return is still visible instead of
        # disappearing once the status flips to returned.
        detail[AlertType.RETURNED] = "包裹退回寄件人"

    return detail
