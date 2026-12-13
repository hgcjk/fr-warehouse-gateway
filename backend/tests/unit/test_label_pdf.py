"""PDF label rendering (100 x 150 mm, Code128, Latin-1 only)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal

from app.carriers.base import Address
from app.labels.pdf import render_label
from app.models.order import Order
from app.models.shipment import Shipment

SENDER = Address(
    name="Entrepot Demo",
    company="ENTREPOT DEMO",
    line1="12 rue des Docks",
    postcode="93200",
    city="Saint-Denis",
    phone="0102030405",
)


def make_shipment(**overrides: object) -> Shipment:
    values: dict[str, object] = {
        "id": 1,
        "merchant_id": 1,
        "order_ref": "LABEL-1",
        "order_id": 1,
        "reference": "OW-DEMO-LABEL-1",
        "carrier": "colissimo",
        "service": "colissimo_home",
        "status": "created",
        "tracking_number": "6A00000000001",
        "request_hash": "h" * 64,
        "attempts": 1,
        "created_at": datetime(2026, 12, 13, 10, 0, tzinfo=UTC),
        "updated_at": datetime(2026, 12, 13, 10, 0, tzinfo=UTC),
    }
    values.update(overrides)
    return Shipment(**values)  # type: ignore[arg-type]


def make_order(**overrides: object) -> Order:
    values: dict[str, object] = {
        "id": 1,
        "merchant_id": 1,
        "order_ref": "LABEL-1",
        "recipient_name": "Camille Martin",
        "address_line": "3 cours Napoleon",
        "city": "Ajaccio",
        "postcode": "20000",
        "country": "FR",
        "weight_kg": Decimal("2.300"),
        "length_cm": Decimal("30.0"),
        "width_cm": Decimal("20.0"),
        "height_cm": Decimal("15.0"),
    }
    values.update(overrides)
    return Order(**values)  # type: ignore[arg-type]


def test_label_is_a_pdf_with_100_by_150_mm_page() -> None:
    pdf = render_label(shipment=make_shipment(), order=make_order(), sender=SENDER)

    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 1000
    match = re.search(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\]", pdf)
    assert match is not None, "the PDF has no MediaBox"
    width_pt = float(match.group(3))
    height_pt = float(match.group(4))
    assert abs(width_pt - 283.46) < 1  # 100 mm
    assert abs(height_pt - 425.20) < 1  # 150 mm


def test_non_latin1_text_does_not_break_rendering() -> None:
    pdf = render_label(
        shipment=make_shipment(tracking_number="6A00000000002"),
        order=make_order(
            recipient_name="张伟",
            address_line="3 cours Napoléon 路",
            city="Saint-Denis",
        ),
        sender=SENDER,
    )

    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 1000
