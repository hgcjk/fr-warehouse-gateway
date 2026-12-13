"""Response model for GET /pickup-points (the contract exported to api/openapi.yaml)."""

from decimal import Decimal

from pydantic import BaseModel


class PickupPointOut(BaseModel):
    id: str
    name: str
    address: str
    postcode: str
    city: str
    country: str
    latitude: Decimal | None
    longitude: Decimal | None
    opening_hours: dict[str, str]
