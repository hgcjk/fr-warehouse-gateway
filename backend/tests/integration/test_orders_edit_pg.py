"""PATCH /orders/{order_id}: validation, shipping lock and merchant isolation (T019)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.core.security import encode_jwt
from app.db.session import get_session
from app.main import app
from app.models import Merchant, Order, Shipment, ShipmentStatus

pytestmark = [pytest.mark.pg, pytest.mark.real_auth]

API_KEYS = "ka:A,kb:B"
HEADERS_A = {"X-API-Key": "ka"}
HEADERS_B = {"X-API-Key": "kb"}


def truncate(session_factory) -> None:
    with session_factory() as session:
        session.execute(
            text(
                "TRUNCATE alerts, tracking_events, shipments, orders, merchants "
                "RESTART IDENTITY CASCADE"
            )
        )
        session.commit()


@pytest.fixture
def session_factory(pg_engine):
    factory = sessionmaker(bind=pg_engine, expire_on_commit=False)
    truncate(factory)
    yield factory
    truncate(factory)


@pytest.fixture(autouse=True)
def _api_keys(monkeypatch):
    monkeypatch.setattr(settings, "merchant_api_keys", API_KEYS)


@pytest.fixture
def merchant_ids(session_factory) -> dict[str, int]:
    with session_factory() as session:
        merchant_a = Merchant(code="A", name="Merchant A", api_key_hash="a" * 64)
        merchant_b = Merchant(code="B", name="Merchant B", api_key_hash="b" * 64)
        session.add_all([merchant_a, merchant_b])
        session.commit()
        return {"A": merchant_a.id, "B": merchant_b.id}


@pytest.fixture
def client(session_factory):
    def override_get_session():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def token_headers(role: str) -> dict[str, str]:
    token = encode_jwt(
        {
            "sub": role,
            "role": role,
            "exp": int((datetime.now(UTC) + timedelta(hours=1)).timestamp()),
        },
        settings.jwt_secret,
    )
    return {"Authorization": f"Bearer {token}"}


def operator_headers() -> dict[str, str]:
    return token_headers("operator")


def add_order(
    session_factory, merchant_id: int, order_ref: str, **overrides: object
) -> int:
    values: dict[str, object] = {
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
    status: ShipmentStatus,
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
            reference=f"REF-{order_ref}",
            carrier="colissimo",
            service="colissimo_home",
            status=status.value,
            tracking_number="TRACK-1" if status is ShipmentStatus.CREATED else None,
            request_hash="h" * 64,
            attempts=1,
        )
        session.add(shipment)
        session.commit()
        return shipment.id


def test_update_address_and_parcel_fields(client, session_factory, merchant_ids) -> None:
    order_id = add_order(session_factory, merchant_ids["A"], "EDIT-1")

    response = client.patch(
        f"/orders/{order_id}",
        json={
            "address_line": "2 place Bellecour",
            "city": "Lyon",
            "postcode": "69002",
            "weight_kg": "3.250",
            "length_cm": "40.0",
        },
        headers=operator_headers(),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == order_id
    assert body["order_ref"] == "EDIT-1"
    assert body["recipient_name"] == "Camille Martin"
    assert body["address_line"] == "2 place Bellecour"
    assert body["city"] == "Lyon"
    assert body["postcode"] == "69002"
    assert body["country"] == "FR"
    assert body["weight_kg"] == "3.250"
    assert body["length_cm"] == "40.0"
    assert body["width_cm"] == "20.0"
    assert body["shipment"] is None

    with session_factory() as session:
        order = session.get(Order, order_id)
        assert order is not None
        assert order.address_line == "2 place Bellecour"
        assert order.city == "Lyon"
        assert order.weight_kg == Decimal("3.250")
        assert order.length_cm == Decimal("40.0")
        assert order.width_cm == Decimal("20.0")


def test_invalid_values_are_rejected_with_422_and_not_saved(
    client, session_factory, merchant_ids
) -> None:
    order_id = add_order(session_factory, merchant_ids["A"], "EDIT-INVALID")
    headers = operator_headers()

    for payload in (
        {"postcode": "7500"},
        {"postcode": "75O11"},
        {"weight_kg": "0"},
        {"weight_kg": "-1"},
        {"recipient_name": ""},
        {"recipient_name": None},
    ):
        response = client.patch(f"/orders/{order_id}", json=payload, headers=headers)
        assert response.status_code == 422, (payload, response.text)

    with session_factory() as session:
        order = session.get(Order, order_id)
        assert order is not None
        assert order.postcode == "75011"
        assert order.weight_kg == Decimal("1.250")
        assert order.recipient_name == "Camille Martin"


@pytest.mark.parametrize("status", [ShipmentStatus.CREATED, ShipmentStatus.PENDING])
def test_shipped_order_is_locked(
    client, session_factory, merchant_ids, status
) -> None:
    order_id = add_order(session_factory, merchant_ids["A"], f"EDIT-LOCKED-{status.value}")
    add_shipment(session_factory, merchant_ids["A"], f"EDIT-LOCKED-{status.value}", status)

    response = client.patch(
        f"/orders/{order_id}",
        json={"city": "Marseille"},
        headers=operator_headers(),
    )

    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "order_locked"
    assert status.value in body["message"]
    with session_factory() as session:
        order = session.get(Order, order_id)
        assert order is not None
        assert order.city == "Paris"


def test_failed_shipment_order_can_be_edited(
    client, session_factory, merchant_ids
) -> None:
    order_id = add_order(session_factory, merchant_ids["A"], "EDIT-FAILED")
    add_shipment(session_factory, merchant_ids["A"], "EDIT-FAILED", ShipmentStatus.FAILED)

    response = client.patch(
        f"/orders/{order_id}",
        json={"city": "Marseille", "height_cm": None},
        headers=operator_headers(),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["city"] == "Marseille"
    assert body["height_cm"] is None
    assert body["shipment"]["status"] == "failed"
    with session_factory() as session:
        order = session.get(Order, order_id)
        assert order is not None
        assert order.city == "Marseille"
        assert order.height_cm is None


def test_another_merchants_order_is_a_404(client, session_factory, merchant_ids) -> None:
    order_id = add_order(session_factory, merchant_ids["A"], "EDIT-OTHER")

    foreign = client.patch(
        f"/orders/{order_id}",
        json={"city": "Lyon"},
        headers=HEADERS_B,
    )
    missing = client.patch(
        "/orders/999999",
        json={"city": "Lyon"},
        headers=operator_headers(),
    )

    assert foreign.status_code == 404, foreign.text
    assert foreign.json()["code"] == "order_not_found"
    assert missing.status_code == 404, missing.text
    assert missing.json()["code"] == "order_not_found"


def test_owner_api_key_can_edit_its_order(client, session_factory, merchant_ids) -> None:
    order_id = add_order(session_factory, merchant_ids["A"], "EDIT-OWN")

    response = client.patch(
        f"/orders/{order_id}",
        json={"recipient_name": "Lea Moreau"},
        headers=HEADERS_A,
    )

    assert response.status_code == 200, response.text
    assert response.json()["recipient_name"] == "Lea Moreau"


def test_viewer_cannot_edit_an_order(client, session_factory, merchant_ids) -> None:
    order_id = add_order(session_factory, merchant_ids["A"], "EDIT-VIEWER")

    response = client.patch(
        f"/orders/{order_id}",
        json={"city": "Lyon"},
        headers=token_headers("viewer"),
    )

    assert response.status_code == 403, response.text
    assert response.json()["code"] == "forbidden"
