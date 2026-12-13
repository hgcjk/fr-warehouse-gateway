"""Response models for the operations dashboard."""

from datetime import datetime

from pydantic import BaseModel


class StatusCount(BaseModel):
    status: str
    count: int


class CarrierCount(BaseModel):
    carrier: str
    count: int


class DashboardSummary(BaseModel):
    pending_orders: int
    shipped_today: int
    failed_shipments: int
    unknown_shipments: int
    open_alerts: int
    by_status: list[StatusCount]
    by_carrier: list[CarrierCount]
    by_tracking_status: list[StatusCount]
    generated_at: datetime
