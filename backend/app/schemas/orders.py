"""Request / response models for the order import and listing endpoints."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator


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


class OrderUpdate(BaseModel):
    """Editable order fields; omitted fields keep their stored value."""

    recipient_name: str | None = Field(default=None, min_length=1, max_length=200)
    address_line: str | None = Field(default=None, min_length=1, max_length=300)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    postcode: str | None = Field(default=None, min_length=5, max_length=5, pattern=r"^\d{5}$")
    weight_kg: Decimal | None = Field(default=None, gt=0, le=1000)
    length_cm: Decimal | None = Field(default=None, gt=0)
    width_cm: Decimal | None = Field(default=None, gt=0)
    height_cm: Decimal | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _reject_null_for_required_fields(self):
        # Dimensions may be cleared with null; the other fields are NOT NULL.
        for field in (
            "recipient_name",
            "address_line",
            "city",
            "postcode",
            "weight_kg",
        ):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} 不能为 null")
        return self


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
