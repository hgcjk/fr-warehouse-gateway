"""Shipments API against PostgreSQL: idempotency, fallback and label PDF (T007)."""

from __future__ import annotations

from decimal import Decimal
from functools import partial

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_registry, get_shipping_service
from app.carriers.base import Label
from app.carriers.colissimo import ColissimoAdapter
from app.carriers.errors import RetryableError
from app.carriers.fallback import FallbackPolicy
from app.carriers.guarded import GuardedAdapter
from app.carriers.ratelimit import TokenBucket
from app.carriers.retry import call_with_retry
from app.db.session import get_session
from app.main import app
from app.models import Merchant, Order, Shipment, ShipmentStatus
from app.shipping.quoting import quote_for_request
from app.shipping.service import ShippingService
from mock_services import mock_transport
from mock_services.colissimo import ColissimoMock
from tests.integration.test_shipping_fallback_pg import FakeAdapter

pytestmark = pytest.mark.pg

MERCHANT_CODE = "DEMO"


def add_order(session_factory, merchant_id: int, order_ref: str, **overrides: object) -> int:
    values: dict[str, object] = {
        "order_ref": order_ref,
        "recipient_name": "Camille Martin",
        "address_line": "14 rue de la Roquette",
        "city": "Paris",
        "postcode": "75011",
        "country": "FR",
        "weight_kg": Decimal("2.300"),
        "length_cm": Decimal("30.0"),
        "width_cm": Decimal("20.0"),
        "height_cm": Decimal("15.0"),
    }
    values.update(overrides)
    with session_factory() as session:
        order = Order(merchant_id=merchant_id, **values)
        session.add(order)
        session.commit()
        return order.id


def add_shipment(
    session_factory,
    merchant_id: int,
    order_ref: str,
    *,
    status: ShipmentStatus,
    tracking_number: str | None = None,
) -> int:
    with session_factory() as session:
        order = session.scalar(
            select(Order).where(
                Order.merchant_id == merchant_id,
                Order.order_ref == order_ref,
            )
        )
        assert order is not None
        shipment = Shipment(
            merchant_id=merchant_id,
            order_ref=order_ref,
            order_id=order.id,
            reference=f"OW-DEMO-{order_ref}",
            carrier="colissimo",
            service="colissimo_home",
            status=status.value,
            tracking_number=tracking_number,
            request_hash="h" * 64,
            attempts=1,
        )
        session.add(shipment)
        session.commit()
        return shipment.id


class ResolvingFakeAdapter(FakeAdapter):
    """FakeAdapter that answers ``find_label`` with a fixed label."""

    def __init__(self, code: str, label: Label) -> None:
        super().__init__(code)
        self.label = label

    def find_label(self, reference: str) -> Label | None:
        return self.label


def shipment_payload(
    order_ref: str,
    *,
    carrier: str = "colissimo",
    service: str = "colissimo_home",
    **overrides: object,
) -> dict[str, object]:
    values: dict[str, object] = {
        "merchant_code": MERCHANT_CODE,
        "order_ref": order_ref,
        "carrier": carrier,
        "service": service,
    }
    values.update(overrides)
    return values


@pytest.fixture
def session_factory(pg_engine):
    return sessionmaker(bind=pg_engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
def clean_db(pg_engine):
    def truncate() -> None:
        with pg_engine.begin() as connection:
            connection.execute(
                text("TRUNCATE shipments, orders, merchants RESTART IDENTITY CASCADE")
            )

    truncate()
    yield
    truncate()


@pytest.fixture
def merchant_id(clean_db, session_factory) -> int:
    with session_factory() as session:
        merchant = Merchant(code=MERCHANT_CODE, name="演示商户", api_key_hash="x" * 64)
        session.add(merchant)
        session.commit()
        return merchant.id


@pytest.fixture
def client_factory(session_factory):
    clients: list[TestClient] = []

    def make(adapters):
        service = ShippingService(
            session_factory,
            adapters,
            wait_timeout=1.0,
            poll_interval=0.01,
            quoter=quote_for_request,
            fallback_policy=FallbackPolicy(),
        )

        def override_get_session():
            with session_factory() as session:
                yield session

        app.dependency_overrides[get_session] = override_get_session
        app.dependency_overrides[get_shipping_service] = lambda: service
        app.dependency_overrides[get_registry] = lambda: adapters
        client = TestClient(app)
        clients.append(client)
        return client

    yield make
    app.dependency_overrides.clear()
    for client in clients:
        client.close()


def test_create_201_then_same_request_200_with_the_same_id(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "API-1")
    adapter = FakeAdapter("colissimo")
    client = client_factory({"colissimo": adapter})

    first = client.post("/shipments", json=shipment_payload("API-1"))

    assert first.status_code == 201, first.text
    body = first.json()
    assert body["status"] == "created"
    assert body["reference"] == "OW-DEMO-API-1"
    assert body["tracking_number"] == "TRACK-colissimo-1"
    assert body["label_url"] == f"/shipments/{body['id']}/label.pdf"
    assert Decimal(body["price_eur"]) > 0
    assert body["attempts"] == 1
    assert body["alternatives"] == []
    assert body["created_at"] and body["updated_at"]

    second = client.post("/shipments", json=shipment_payload("API-1"))

    assert second.status_code == 200, second.text
    assert second.json()["id"] == body["id"]
    assert adapter.create_calls == 1

    fetched = client.get(f"/shipments/{body['id']}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["tracking_number"] == body["tracking_number"]


def test_same_order_with_a_different_service_conflicts(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "CONFLICT-1")
    client = client_factory(
        {
            "colissimo": FakeAdapter("colissimo"),
            "mondial_relay": FakeAdapter("mondial_relay"),
        }
    )
    assert client.post("/shipments", json=shipment_payload("CONFLICT-1")).status_code == 201

    response = client.post(
        "/shipments",
        json=shipment_payload("CONFLICT-1", carrier="mondial_relay", service="mondial_relay_home"),
    )

    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "idempotency_conflict"
    assert body["message"]
    assert body["details"] is None


def test_missing_order_is_a_unified_404(
    client_factory, session_factory, merchant_id
) -> None:
    client = client_factory({"colissimo": FakeAdapter("colissimo")})

    response = client.post("/shipments", json=shipment_payload("NO-SUCH-ORDER"))

    assert response.status_code == 404, response.text
    body = response.json()
    assert body["code"] == "order_not_found"
    assert body["details"] is None


def test_unavailable_service_is_a_422_with_the_reason(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "OVERSEAS-1", postcode="97400", city="Saint-Denis")
    client = client_factory({"colissimo": FakeAdapter("colissimo")})

    response = client.post(
        "/shipments",
        json=shipment_payload(
            "OVERSEAS-1",
            carrier="colissimo",
            service="colissimo_pickup",
            pickup_point_id="P-1",
        ),
    )

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "service_unavailable"
    assert "zone_not_served" in body["message"]


def test_pickup_service_requires_a_pickup_point(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "PICKUP-1")
    client = client_factory({"colissimo": FakeAdapter("colissimo")})

    response = client.post(
        "/shipments",
        json=shipment_payload("PICKUP-1", carrier="colissimo", service="colissimo_pickup"),
    )

    assert response.status_code == 422, response.text
    assert response.json()["code"] == "pickup_point_required"


def test_simtimeout_is_reconciled_by_lookup(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "SIMTIMEOUT")
    mock = ColissimoMock("123456", "test-password")
    http_client = httpx.Client(transport=mock_transport(mock.handle))
    try:
        inner = ColissimoAdapter(
            http_client,
            "http://colissimo.mock",
            "123456",
            "test-password",
        )
        adapter = GuardedAdapter(
            inner,
            TokenBucket(1000.0, 100, carrier="colissimo"),
            retry=partial(call_with_retry, sleep=lambda _seconds: None),
        )
        client = client_factory({"colissimo": adapter})
        response = client.post("/shipments", json=shipment_payload("SIMTIMEOUT"))
    finally:
        http_client.close()

    assert response.status_code in (200, 201), response.text
    body = response.json()
    assert body["status"] == "created"
    reference = "OW-DEMO-SIMTIMEOUT"
    assert body["tracking_number"] == mock.labels[reference][0]
    assert len(mock.labels[reference]) == 1


def test_over_threshold_failure_returns_alternatives_then_confirmation_creates(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "FALLBACK-1", postcode="20000", city="Ajaccio")
    primary = FakeAdapter(
        "colissimo",
        create_effects=[RetryableError("colissimo", "503")],
    )
    backup = FakeAdapter("mondial_relay")
    client = client_factory({"colissimo": primary, "mondial_relay": backup})

    failed = client.post("/shipments", json=shipment_payload("FALLBACK-1"))

    assert failed.status_code == 200, failed.text
    body = failed.json()
    assert body["status"] == "failed"
    assert body["alternatives"]
    option = body["alternatives"][0]
    assert option["carrier"] == "mondial_relay"
    assert option["service"] == "mondial_relay_home"
    assert Decimal(option["extra_eur"]) > Decimal("1.00")
    assert "需确认" in (body["last_error"] or "")

    confirmed = client.post(
        f"/shipments/{body['id']}/confirm-fallback",
        json={"carrier": option["carrier"], "service": option["service"]},
    )

    assert confirmed.status_code == 200, confirmed.text
    created = confirmed.json()
    assert created["status"] == "created"
    assert created["carrier"] == "mondial_relay"
    assert created["service"] == "mondial_relay_home"
    assert created["label_url"] == f"/shipments/{created['id']}/label.pdf"
    assert backup.create_calls == 1


def test_failed_shipment_detail_recomputes_alternatives_and_offers_confirm(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "DETAIL-FALLBACK-1", postcode="20000", city="Ajaccio")
    primary = FakeAdapter(
        "colissimo",
        create_effects=[RetryableError("colissimo", "503")],
    )
    backup = FakeAdapter("mondial_relay")
    client = client_factory({"colissimo": primary, "mondial_relay": backup})

    failed = client.post("/shipments", json=shipment_payload("DETAIL-FALLBACK-1"))
    assert failed.status_code == 200, failed.text
    assert failed.json()["status"] == "failed"
    failed_id = failed.json()["id"]

    # Alternatives are not stored; reopening the details recomputes them.
    detail = client.get(f"/shipments/{failed_id}")

    assert detail.status_code == 200, detail.text
    alternatives = detail.json()["alternatives"]
    assert alternatives
    option = next(item for item in alternatives if item["carrier"] == "mondial_relay")
    assert option["service"] == "mondial_relay_home"
    assert option["delivery_mode"] == "home"
    assert Decimal(option["extra_eur"]) > Decimal("1.00")

    confirmed = client.post(
        f"/shipments/{failed_id}/confirm-fallback",
        json={"carrier": option["carrier"], "service": option["service"]},
    )

    assert confirmed.status_code == 200, confirmed.text
    created = confirmed.json()
    assert created["status"] == "created"
    assert created["carrier"] == "mondial_relay"
    assert created["service"] == "mondial_relay_home"
    assert backup.create_calls == 1


def test_created_shipment_detail_has_no_alternatives(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "DETAIL-CREATED-1")
    client = client_factory({"colissimo": FakeAdapter("colissimo")})

    created = client.post("/shipments", json=shipment_payload("DETAIL-CREATED-1"))
    assert created.status_code == 201, created.text

    detail = client.get(f"/shipments/{created.json()['id']}")

    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "created"
    assert detail.json()["alternatives"] == []


def test_resolve_settles_an_unknown_shipment(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "RESOLVE-1")
    reference = "OW-DEMO-RESOLVE-1"
    adapter = ResolvingFakeAdapter(
        "colissimo",
        Label("colissimo", reference, "TRACK-RESOLVED"),
    )
    shipment_id = add_shipment(
        session_factory,
        merchant_id,
        "RESOLVE-1",
        status=ShipmentStatus.UNKNOWN,
    )
    client = client_factory({"colissimo": adapter})

    response = client.post(f"/shipments/{shipment_id}/resolve")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "created"
    assert body["tracking_number"] == "TRACK-RESOLVED"
    assert body["label_url"] == f"/shipments/{shipment_id}/label.pdf"


def test_label_pdf_409_before_creation_and_200_after(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "LABEL-WAIT")
    add_order(session_factory, merchant_id, "LABEL-OK")
    failed_id = add_shipment(
        session_factory,
        merchant_id,
        "LABEL-WAIT",
        status=ShipmentStatus.FAILED,
    )
    client = client_factory({"colissimo": FakeAdapter("colissimo")})

    not_ready = client.get(f"/shipments/{failed_id}/label.pdf")

    assert not_ready.status_code == 409, not_ready.text
    assert not_ready.json()["code"] == "label_not_ready"

    created = client.post("/shipments", json=shipment_payload("LABEL-OK"))
    assert created.status_code == 201, created.text
    body = created.json()

    label = client.get(body["label_url"])

    assert label.status_code == 200, label.text
    assert label.headers["content-type"].startswith("application/pdf")
    assert label.content.startswith(b"%PDF")
    assert len(label.content) > 1000
    assert (
        label.headers["content-disposition"]
        == f'inline; filename="{body["reference"]}.pdf"'
    )


def test_missing_shipment_is_a_unified_404(client_factory) -> None:
    client = client_factory({"colissimo": FakeAdapter("colissimo")})

    response = client.get("/shipments/123456")

    assert response.status_code == 404, response.text
    assert response.json()["code"] == "shipment_not_found"
