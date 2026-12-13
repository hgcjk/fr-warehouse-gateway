"""Daily demo reset against PostgreSQL (T013)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import sessionmaker

from app.carriers.base import (
    CarrierAdapter,
    Label,
    LabelRequest,
    PickupPoint,
)
from app.carriers.base import TrackingEvent as CarrierTrackingEvent
from app.models import Alert, Merchant, Order, Shipment, ShipmentStatus, TrackingEvent
from app.shipping.service import ShippingService
from scripts.reset_demo import reset

pytestmark = pytest.mark.pg

TRUNCATE_ALL = (
    "TRUNCATE alerts, tracking_events, shipments, orders, merchants RESTART IDENTITY CASCADE"
)


@pytest.fixture
def session_factory(pg_engine):
    factory = sessionmaker(bind=pg_engine, expire_on_commit=False)
    with factory() as session:
        session.execute(text(TRUNCATE_ALL))
        session.commit()
    yield factory
    with factory() as session:
        session.execute(text(TRUNCATE_ALL))
        session.commit()


def order_values(merchant_id: int, order_ref: str) -> dict[str, object]:
    return {
        "merchant_id": merchant_id,
        "order_ref": order_ref,
        "recipient_name": "Camille Martin",
        "address_line": "14 rue de la Roquette",
        "city": "Paris",
        "postcode": "75011",
        "country": "FR",
        "weight_kg": Decimal("1.250"),
        "length_cm": Decimal("30.0"),
        "width_cm": Decimal("20.0"),
        "height_cm": Decimal("15.0"),
    }


def test_reset_clears_transactional_tables_and_keeps_merchants(session_factory):
    with session_factory() as session:
        demo = Merchant(code="DEMO", name="Existing demo", api_key_hash="d" * 64)
        other = Merchant(code="OTHER", name="Other shop", api_key_hash="o" * 64)
        session.add_all([demo, other])
        session.flush()
        order = Order(**order_values(demo.id, "OLD-1"))
        session.add(order)
        session.flush()
        shipment = Shipment(
            merchant_id=demo.id,
            order_ref="OLD-1",
            order_id=order.id,
            reference="OW-DEMO-OLD-1",
            carrier="colissimo",
            service="colissimo_home",
            status=ShipmentStatus.CREATED.value,
            request_hash="h" * 64,
            attempts=1,
        )
        session.add(shipment)
        session.flush()
        session.add(Alert(shipment_id=shipment.id, alert_type="stale"))
        session.add(
            TrackingEvent(
                shipment_id=shipment.id,
                occurred_at=datetime(2026, 1, 1, tzinfo=UTC),
                carrier_code="laposte_suivi",
                status="in_transit",
            )
        )
        session.commit()
        demo_id = demo.id

    created = reset(session_factory, with_shipments=False)

    assert created == 10
    with session_factory() as session:
        merchants = {
            merchant.code: merchant for merchant in session.scalars(select(Merchant))
        }
        assert set(merchants) == {"DEMO", "OTHER"}
        assert merchants["DEMO"].id == demo_id
        assert merchants["DEMO"].name == "Existing demo"
        assert session.scalar(select(func.count()).select_from(Order)) == 10
        assert session.scalar(select(func.count()).select_from(Shipment)) == 0
        assert session.scalar(select(func.count()).select_from(Alert)) == 0
        assert session.scalar(select(func.count()).select_from(TrackingEvent)) == 0
        assert session.scalar(
            select(func.count()).select_from(Order).where(Order.merchant_id == demo_id)
        ) == 10


class RecordingAdapter(CarrierAdapter):
    code = "colissimo"

    def __init__(self) -> None:
        self.requests: list[LabelRequest] = []

    def create_label(self, request: LabelRequest) -> Label:
        self.requests.append(request)
        return Label(self.code, request.reference, f"TRACK-{len(self.requests)}")

    def track(self, tracking_number: str) -> list[CarrierTrackingEvent]:
        return []

    def find_pickup_points(
        self, postcode: str, country: str = "FR", limit: int = 10
    ) -> list[PickupPoint]:
        return []


def test_reset_with_shipments_creates_four_labels(session_factory, monkeypatch):
    import app.api.deps as deps

    adapter = RecordingAdapter()
    service = ShippingService(session_factory, {"colissimo": adapter})
    monkeypatch.setattr(deps, "get_shipping_service", lambda: service)

    created = reset(session_factory, with_shipments=True)

    assert created == 10
    assert len(adapter.requests) == 4
    assert [request.reference for request in adapter.requests] == [
        "OW-DEMO-DEMO-0001",
        "OW-DEMO-DEMO-0002",
        "OW-DEMO-DEMO-0003",
        "OW-DEMO-DEMO-0004",
    ]
    assert all(request.service == "colissimo_home" for request in adapter.requests)
    with session_factory() as session:
        shipments = list(session.scalars(select(Shipment).order_by(Shipment.id)))
        assert len(shipments) == 4
        assert {shipment.order_ref for shipment in shipments} == {
            "DEMO-0001",
            "DEMO-0002",
            "DEMO-0003",
            "DEMO-0004",
        }
        assert all(shipment.status == ShipmentStatus.CREATED.value for shipment in shipments)
        assert all(shipment.tracking_number for shipment in shipments)
