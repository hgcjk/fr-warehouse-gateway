"""Read-only tariff models (the JSON files are the source of truth)."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class TariffWeightBandOut(BaseModel):
    max_kg: str
    price: str


class TariffWeightRuleOut(BaseModel):
    """Mirror of the two weight-rule types used by the tariff files."""

    type: str
    bands: list[TariffWeightBandOut] = Field(default_factory=list)
    first_kg: str | None = None
    first_price: str | None = None
    step_kg: str | None = None
    step_price: str | None = None


class TariffSurchargeOut(BaseModel):
    code: str
    label: str
    # Exactly one of amount / percent is set, as in the tariff file.
    amount: str | None = None
    percent: str | None = None
    zones: list[str] | None = None


class TariffVersionOut(BaseModel):
    valid_from: date
    valid_to: date | None
    weight_rule: TariffWeightRuleOut
    # Zone -> base price, mirroring the "zones" object of the tariff file.
    zones: dict[str, str]
    transit_days: dict[str, int]
    max_weight_kg: str
    max_length_cm: str | None
    volumetric_divisor: str | None
    minimum_charge: str
    surcharges: list[TariffSurchargeOut] = Field(default_factory=list)


class TariffOut(BaseModel):
    carrier: str
    service: str
    name: str
    delivery_mode: Literal["home", "pickup"]
    source: str
    versions: list[TariffVersionOut] = Field(default_factory=list)
