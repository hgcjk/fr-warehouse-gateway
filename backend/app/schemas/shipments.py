"""Request / response models for the shipment endpoints."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

ShipmentStatus = Literal["pending", "creating", "created", "failed", "unknown", "cancelled"]
BatchOutcome = Literal[
    "created",
    "existing",
    "pending",
    "needs_confirmation",
    "failed",
    "error",
]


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
    order_id: int | None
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
    cancelled_at: datetime | None
    cancel_reason: str | None
    cancelled_by: str | None
    label_url: str | None


class ShipmentPage(BaseModel):
    items: list[ShipmentOut]
    total: int
    page: int
    page_size: int


class ShipmentCancel(BaseModel):
    reason: str = Field(min_length=1, max_length=200)


class FallbackConfirm(BaseModel):
    carrier: str = Field(min_length=1, max_length=32)
    service: str = Field(min_length=1, max_length=64)


class BatchShipmentRequest(BaseModel):
    merchant_code: str = Field(min_length=1, max_length=32)
    order_refs: list[str] = Field(min_length=1, max_length=100)
    mode: Literal["cheapest", "fixed"]
    carrier: str | None = Field(default=None, min_length=1, max_length=32)
    service: str | None = Field(default=None, min_length=1, max_length=64)
    delivery_mode: Literal["home", "pickup"] | None = None

    @model_validator(mode="after")
    def _fixed_mode_needs_a_channel(self) -> "BatchShipmentRequest":
        if self.mode == "fixed" and (not self.carrier or not self.service):
            raise ValueError("mode=fixed requires both carrier and service")
        return self


class BatchShipmentItem(BaseModel):
    order_ref: str
    outcome: BatchOutcome
    shipment_id: int | None = None
    tracking_number: str | None = None
    carrier: str | None = None
    service: str | None = None
    price_eur: Decimal | None = None
    message: str | None = None


class BatchSummary(BaseModel):
    created: int = 0
    existing: int = 0
    pending: int = 0
    needs_confirmation: int = 0
    failed: int = 0
    error: int = 0


class BatchShipmentResult(BaseModel):
    items: list[BatchShipmentItem]
    summary: BatchSummary


class BatchLabelsRequest(BaseModel):
    shipment_ids: list[int] = Field(min_length=1, max_length=200)
