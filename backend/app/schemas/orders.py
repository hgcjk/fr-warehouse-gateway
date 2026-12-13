"""Request / response models for the order import and listing endpoints."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class OrderIn(BaseModel):
    order_ref: str = Field(min_length=1, max_length=64)
    recipient_name: str = Field(min_length=1, max_length=200)
    address_line: str = Field(min_length=1, max_length=300)
    city: str = Field(min_length=1, max_length=100)
    postcode: str = Field(min_length=4, max_length=10)
    country: str = Field(default="FR", min_length=2, max_length=2)
    weight_kg: Decimal = Field(gt=0, le=1000)
    length_cm: Decimal | None = Field(default=None, gt=0)
    width_cm: Decimal | None = Field(default=None, gt=0)
    height_cm: Decimal | None = Field(default=None, gt=0)


class OrderImportRequest(BaseModel):
    merchant_code: str
    orders: list[OrderIn] = Field(min_length=1, max_length=1000)


class ImportIssue(BaseModel):
    row: int = Field(ge=1, description="Data row, 1-based")
    order_ref: str | None = None
    reason: str


class OrderImportResult(BaseModel):
    created: int
    skipped: list[ImportIssue]
    errors: list[ImportIssue]


class ShipmentSummary(BaseModel):
    id: int
    status: Literal["pending", "creating", "created", "failed", "unknown"]
    carrier: str
    service: str
    tracking_number: str | None


class OrderOut(BaseModel):
    id: int
    order_ref: str
    recipient_name: str
    address_line: str
    city: str
    postcode: str
    country: str
    weight_kg: Decimal
    length_cm: Decimal | None
    width_cm: Decimal | None
    height_cm: Decimal | None
    created_at: datetime
    shipment: ShipmentSummary | None


class OrderPage(BaseModel):
    items: list[OrderOut]
    total: int
    page: int
    page_size: int
