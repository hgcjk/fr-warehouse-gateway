"""Response models for the tracking timeline and the alert board."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.tracking.rules import AlertType


class TrackingEventOut(BaseModel):
    occurred_at: datetime
    code: str
    status: str
    label: str


class TrackingOut(BaseModel):
    shipment_id: int
    tracking_number: str | None
    tracking_status: str | None
    last_polled_at: datetime | None
    events: list[TrackingEventOut]


class AlertOut(BaseModel):
    id: int
    shipment_id: int
    order_ref: str
    carrier: str
    tracking_number: str | None
    alert_type: AlertType
    state: Literal["open", "resolved"]
    detail: str
    opened_at: datetime
    resolved_at: datetime | None


class AlertPage(BaseModel):
    items: list[AlertOut]
    total: int
    page: int
    page_size: int
