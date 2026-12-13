"""Quote and address helpers used by the shipment API (ADR 0004)."""

from __future__ import annotations

from app.carriers.base import Address
from app.config import settings
from app.rating.pipeline import Quote, quote_all
from app.rating.service import get_tariffs, today
from app.rating.zones import classify_postcode
from app.shipping.service import ShipmentRequest


def quote_for_request(req: ShipmentRequest) -> list[Quote]:
    """Available quotes for the request's parcel and destination on today's tariffs."""
    zone = classify_postcode(req.recipient.postcode, req.recipient.country)
    return quote_all(get_tariffs(), req.parcel, zone, on=today()).available


def sender_address() -> Address:
    """Warehouse address printed on labels and sent to the carriers."""
    return Address(
        name=settings.warehouse_name,
        company=settings.warehouse_company,
        line1=settings.warehouse_line1,
        postcode=settings.warehouse_postcode,
        city=settings.warehouse_city,
        country="FR",
        phone=settings.warehouse_phone,
    )
