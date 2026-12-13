"""Request / response models for the shipment endpoints."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

ShipmentStatus = Literal["pending", "creating", "created", "failed", "unknown"]


class ShipmentCreate(BaseModel):
    merchant_code: str = Field(min_length=1, max_length=32)
    order_ref: str = Field(min_length=1, max_length=64)
    carrier: str = Field(min_length=1, max_length=32)
    service: str = Field(min_length=1, max_length=64)
    pickup_point_id: str | None = None


class FallbackOptionOut(BaseModel):
    carrier: str
    service: str
    service_name: str
    delivery_mode: Literal["home", "pickup"]
    price_eur: Decimal
    extra_eur: Decimal


class ShipmentOut(BaseModel):
    id: int
    order_ref: str
    reference: str
    carrier: str
    service: str
    status: ShipmentStatus
    tracking_number: str | None
    price_eur: Decimal | None
    attempts: int
    fallback_reason: str | None
    last_error: str | None
    tracking_status: str | None
    alternatives: list[FallbackOptionOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    label_url: str | None


class FallbackConfirm(BaseModel):
    carrier: str = Field(min_length=1, max_length=32)
    service: str = Field(min_length=1, max_length=64)
