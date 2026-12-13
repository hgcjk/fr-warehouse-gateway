"""Merchant isolation on by-id endpoints and alert filtering (T016).

Runs with real authentication (``real_auth``) so the API-key principal carries its
merchant code, and against PostgreSQL like the other API integration tests.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_shipping_service
from app.config import settings
from app.core.security import encode_jwt
from app.db.session import get_session
from app.main import app
from app.models import Alert, Merchant, Order, Shipment, ShipmentStatus
from app.shipping.service import ShippingService
from app.tracking.rules import AlertType
from tests.integration.test_shipping_fallback_pg import FakeAdapter

pytestmark = [pytest.mark.pg, pytest.mark.real_auth]

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
API_KEYS = "ka:A,kb:B"
HEADERS_A = {"X-API-Key": "ka"}
HEADERS_B = {"X-API-Key": "kb"}


@pytest.fixture
def session_factory(pg_engine):
    factory = sessionmaker(bind=pg_engine, expire_on_commit=False)
    truncate(factory)
    yield factory
    truncate(factory)


def truncate(session_factory) -> None:
    with session_factory() as session:
        session.execute(
            text(
                "TRUNCATE alerts, tracking_events, shipments, orders, merchants "
                "RESTART IDENTITY CASCADE"
            )
        )
        session.commit()


@pytest.fixture(autouse=True)
def _api_keys(monkeypatch):
    monkeypatch.setattr(settings, "merchant_api_keys", API_KEYS)


def add_order(session, merchant_id: int, order_ref: str) -> Order:
    order = Order(
        merchant_id=merchant_id,
        order_ref=order_ref,
        recipient_name="Camille Martin",
        address_line="14 rue de la Roquette",
        city="Paris",
        postcode="75011",
        country="FR",
        weight_kg=Decimal("2.300"),
        length_cm=Decimal("30.0"),
        width_cm=Decimal("20.0"),
        height_cm=Decimal("15.0"),
    )
    session.add(order)
    session.flush()
    return order


def add_shipment(session, merchant: Merchant, order: Order) -> Shipment:
    shipment = Shipment(
        merchant_id=merchant.id,
        order_ref=order.order_ref,
        order_id=order.id,
        reference=f"OW-{merchant.code}-{order.order_ref}",
        carrier="colissimo",
        service="colissimo_home",
        status=ShipmentStatus.CREATED.value,
        tracking_number=f"TRACK-{merchant.code}",
        price_eur=Decimal("12.34"),
        request_hash="h" * 64,
        attempts=1,
    )
    session.add(shipment)
    session.flush()
    return shipment


def add_alert(session, shipment: Shipment, detail: str) -> Alert:
    alert = Alert(
        shipment_id=shipment.id,
        alert_type=AlertType.STALE.value,
        state="open",
        detail=detail,
        opened_at=NOW,
    )
    session.add(alert)
    session.flush()
    return alert


@pytest.fixture
def seeded(session_factory):
    with session_factory() as session:
        merchant_a = Merchant(code="A", name="Merchant A", api_key_hash="a" * 64)
        merchant_b = Merchant(code="B", name="Merchant B", api_key_hash="b" * 64)
        session.add_all([merchant_a, merchant_b])
        session.flush()

        shipment_a = add_shipment(
            session, merchant_a, add_order(session, merchant_a.id, "A-1")
        )
        shipment_b = add_shipment(
            session, merchant_b, add_order(session, merchant_b.id, "B-1")
        )
        alert_a = add_alert(session, shipment_a, "A 的告警")
        alert_b = add_alert(session, shipment_b, "B 的告警")
        session.commit()

        return {
            "merchant_a": merchant_a.id,
            "merchant_b": merchant_b.id,
            "shipment_a": shipment_a.id,
            "shipment_b": shipment_b.id,
            "alert_a": alert_a.id,
            "alert_b": alert_b.id,
        }


@pytest.fixture
def client(session_factory):
    def override_get_session():
        with session_factory() as session:
            yield session

    service = ShippingService(
        session_factory,
        {"colissimo": FakeAdapter("colissimo")},
        wait_timeout=1.0,
        poll_interval=0.01,
    )
    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_shipping_service] = lambda: service
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def operator_headers() -> dict[str, str]:
    token = encode_jwt(
        {
            "sub": "operator",
            "role": "operator",
            "exp": int((datetime.now(UTC) + timedelta(hours=1)).timestamp()),
        },
        settings.jwt_secret,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize(
    "path",
    [
        "/shipments/{shipment_id}",
        "/shipments/{shipment_id}/tracking",
        "/shipments/{shipment_id}/label.pdf",
    ],
)
def test_api_key_b_cannot_read_merchant_a_shipment(seeded, client, path):
    target = path.format(shipment_id=seeded["shipment_a"])

    response = client.get(target, headers=HEADERS_B)

    assert response.status_code == 404, response.text
    assert response.json()["code"] == "shipment_not_found"


def test_api_key_b_cannot_confirm_or_resolve_merchant_a_shipment(seeded, client):
    confirm = client.post(
        f"/shipments/{seeded['shipment_a']}/confirm-fallback",
        json={"carrier": "colissimo", "service": "colissimo_home"},
        headers=HEADERS_B,
    )
    resolve = client.post(
        f"/shipments/{seeded['shipment_a']}/resolve",
        headers=HEADERS_B,
    )

    assert confirm.status_code == 404, confirm.text
    assert confirm.json()["code"] == "shipment_not_found"
    assert resolve.status_code == 404, resolve.text
    assert resolve.json()["code"] == "shipment_not_found"


def test_api_key_b_cannot_resolve_merchant_a_alert(seeded, client):
    response = client.post(
        f"/alerts/{seeded['alert_a']}/resolve",
        headers=HEADERS_B,
    )

    assert response.status_code == 404, response.text
    assert response.json()["code"] == "alert_not_found"


def test_api_key_b_can_access_its_own_shipment_and_alert(seeded, client):
    shipment_id = seeded["shipment_b"]
    assert client.get(f"/shipments/{shipment_id}", headers=HEADERS_B).status_code == 200
    assert client.get(f"/shipments/{shipment_id}/tracking", headers=HEADERS_B).status_code == 200
    label = client.get(f"/shipments/{shipment_id}/label.pdf", headers=HEADERS_B)
    assert label.status_code == 200, label.text
    assert label.content.startswith(b"%PDF")

    # The write endpoints accept the owner too; the created state is what rejects
    # the fallback, not the merchant check.
    confirm = client.post(
        f"/shipments/{shipment_id}/confirm-fallback",
        json={"carrier": "colissimo", "service": "colissimo_home"},
        headers=HEADERS_B,
    )
    assert confirm.status_code == 409, confirm.text
    assert confirm.json()["code"] == "invalid_state"
    assert client.post(f"/shipments/{shipment_id}/resolve", headers=HEADERS_B).status_code == 200

    alert = client.post(f"/alerts/{seeded['alert_b']}/resolve", headers=HEADERS_B)
    assert alert.status_code == 200, alert.text
    assert alert.json()["state"] == "resolved"


def test_api_key_b_only_lists_its_own_alerts(seeded, client):
    response = client.get("/alerts", headers=HEADERS_B)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [seeded["alert_b"]]
    assert body["items"][0]["shipment_id"] == seeded["shipment_b"]


def test_api_key_b_cannot_ask_for_merchant_a_alerts(seeded, client):
    response = client.get("/alerts", params={"merchant_code": "A"}, headers=HEADERS_B)

    assert response.status_code == 403, response.text
    assert response.json()["code"] == "forbidden"


def test_api_key_b_can_ask_for_its_own_merchant_alerts(seeded, client):
    response = client.get("/alerts", params={"merchant_code": "B"}, headers=HEADERS_B)

    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == [seeded["alert_b"]]


def test_jwt_operator_sees_all_alerts_and_any_shipment(seeded, client):
    headers = operator_headers()

    alerts = client.get("/alerts", headers=headers)
    assert alerts.status_code == 200, alerts.text
    assert alerts.json()["total"] == 2
    assert client.get(f"/shipments/{seeded['shipment_a']}", headers=headers).status_code == 200
    resolved = client.post(f"/alerts/{seeded['alert_a']}/resolve", headers=headers)
    assert resolved.status_code == 200, resolved.text


def test_alerts_filter_by_shipment_and_merchant(seeded, client):
    a_id = seeded["shipment_a"]
    b_id = seeded["shipment_b"]

    operator = operator_headers()
    by_shipment = client.get("/alerts", params={"shipment_id": a_id}, headers=operator)
    assert by_shipment.status_code == 200, by_shipment.text
    assert by_shipment.json()["total"] == 1
    assert [item["id"] for item in by_shipment.json()["items"]] == [seeded["alert_a"]]

    by_merchant = client.get("/alerts", params={"merchant_code": "A"}, headers=operator)
    assert by_merchant.status_code == 200, by_merchant.text
    assert [item["id"] for item in by_merchant.json()["items"]] == [seeded["alert_a"]]

    own = client.get("/alerts", params={"shipment_id": b_id}, headers=HEADERS_B)
    assert own.status_code == 200, own.text
    assert [item["id"] for item in own.json()["items"]] == [seeded["alert_b"]]

    hidden = client.get("/alerts", params={"shipment_id": a_id}, headers=HEADERS_B)
    assert hidden.status_code == 200, hidden.text
    assert hidden.json()["total"] == 0
    assert hidden.json()["items"] == []
