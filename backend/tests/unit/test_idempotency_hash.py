"""Canonical request fingerprints and carrier references (ADR 0002)."""

import hashlib
from datetime import date
from decimal import Decimal

from app.carriers.base import Address
from app.rating.pipeline import Parcel
from app.shipping.idempotency import IdempotencyConflict, make_reference, request_hash
from app.shipping.service import ShipmentRequest


def test_field_order_does_not_change_the_hash():
    assert request_hash({"order_ref": "A001", "parcel": {"weight_kg": 2}}) == request_hash(
        {"parcel": {"weight_kg": 2}, "order_ref": "A001"}
    )


def test_decimal_uses_the_value_as_given():
    assert request_hash({"price": Decimal("12.30")}) == request_hash({"price": "12.30"})
    assert request_hash({"price": Decimal("12.30")}) != request_hash({"price": Decimal("12.3")})


def test_date_is_serialized_as_isoformat():
    assert request_hash({"day": date(2026, 12, 14)}) == request_hash({"day": "2026-12-14"})


def test_different_content_gets_a_different_hash():
    assert request_hash({"carrier": "colissimo"}) != request_hash({"carrier": "mondial_relay"})


def test_unicode_is_not_escaped():
    assert request_hash({"city": "巴黎"}) == hashlib.sha256('{"city":"巴黎"}'.encode()).hexdigest()


def test_make_reference_keeps_short_values_verbatim():
    assert make_reference("DEMO", "A001-SIMTIMEOUT") == "OW-DEMO-A001-SIMTIMEOUT"


def test_make_reference_hashes_long_values_to_forty_chars():
    order_ref = "A" * 60
    expected = f"OW-DEMO-{hashlib.sha1(order_ref.encode()).hexdigest()}"[:40]
    reference = make_reference("DEMO", order_ref)
    assert reference == expected
    assert len(reference) == 40
    assert reference.startswith("OW-DEMO-")


def test_make_reference_is_stable_and_distinct_for_long_values():
    order_ref = "B" * 60
    assert make_reference("DEMO", order_ref) == make_reference("DEMO", order_ref)
    assert make_reference("DEMO", order_ref) != make_reference("DEMO", order_ref + "C")


def test_conflict_carries_the_shipment_id():
    exc = IdempotencyConflict(42, "different fingerprint")
    assert exc.shipment_id == 42


def _shipment_request(**overrides: object) -> ShipmentRequest:
    values: dict[str, object] = {
        "merchant_id": 1,
        "merchant_code": "DEMO",
        "order_ref": "A001",
        "carrier": "colissimo",
        "service": "colissimo_home",
        "sender": Address(
            name="Entrepot Demo",
            line1="12 rue des Docks",
            postcode="93200",
            city="Saint-Denis",
        ),
        "recipient": Address(
            name="Camille Martin",
            line1="3 cours Napoleon",
            postcode="20000",
            city="Ajaccio",
        ),
        "parcel": Parcel(Decimal("2.3"), Decimal("30"), Decimal("20"), Decimal("15")),
        "price_eur": Decimal("12.30"),
    }
    values.update(overrides)
    return ShipmentRequest(**values)


def test_fingerprint_does_not_change_with_the_price():
    old_price = _shipment_request(price_eur=Decimal("12.30"))
    new_price = _shipment_request(price_eur=Decimal("15.67"))

    assert old_price.fingerprint() == new_price.fingerprint()


def test_fingerprint_changes_with_the_service():
    home = _shipment_request(service="colissimo_home")
    pickup = _shipment_request(service="colissimo_pickup")

    assert home.fingerprint() != pickup.fingerprint()
