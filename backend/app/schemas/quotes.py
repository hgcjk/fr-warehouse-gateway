"""Request / response models for POST /quotes (the contract exported to api/openapi.yaml)."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Money = Decimal
DeliveryMode = Literal["home", "pickup"]


class QuoteRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "weight_kg": "2.3",
                    "length_cm": "30",
                    "width_cm": "20",
                    "height_cm": "15",
                    "postcode": "20000",
                    "country": "FR",
                }
            ]
        }
    )

    weight_kg: Decimal = Field(gt=0, le=1000, decimal_places=3, description="Actual weight, kg")
    length_cm: Decimal | None = Field(default=None, gt=0, le=1000)
    width_cm: Decimal | None = Field(default=None, gt=0, le=1000)
    height_cm: Decimal | None = Field(default=None, gt=0, le=1000)
    postcode: str = Field(min_length=4, max_length=10, description="Destination postcode")
    country: str = Field(default="FR", min_length=2, max_length=2)
    carriers: list[str] | None = Field(
        default=None, description="Only rate these carriers (default: all)"
    )
    delivery_mode: DeliveryMode | None = Field(default=None, description="home or pickup only")
    quote_date: date | None = Field(
        default=None, description="Rate with the tariff valid on this day (default: today, Paris)"
    )


class BreakdownLineOut(BaseModel):
    step: Literal["weight", "zone", "surcharge", "minimum", "rounding"]
    label: str
    amount: Decimal = Field(description="EUR, not rounded except on the rounding line")


class QuoteOut(BaseModel):
    carrier: str
    service: str
    service_name: str
    delivery_mode: DeliveryMode
    price_eur: Decimal = Field(description="Final price, EUR excl. VAT, 2 decimals")
    transit_days: int | None
    chargeable_weight_kg: Decimal
    tariff_valid_from: date
    breakdown: list[BreakdownLineOut]


class UnavailableOut(BaseModel):
    carrier: str
    service: str
    service_name: str
    reason_code: str
    reason: str


class QuoteResponse(BaseModel):
    quote_date: date
    zone: Literal["mainland", "corsica", "overseas", "unsupported"]
    currency: Literal["EUR"] = "EUR"
    available: list[QuoteOut]
    unavailable: list[UnavailableOut]
