"""Shipment list API and order carrier filter against PostgreSQL (T026)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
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


def add_shipment(
    session,
    merchant: Merchant,
    order_ref: str,
    *,
    status: ShipmentStatus,
    carrier: str = "colissimo",
    tracking_number: str | None = None,
) -> Shipment:
    order = session.query(Order).filter_by(
        merchant_id=merchant.id, order_ref=order_ref
    ).one()
    shipment = Shipment(
        merchant_id=merchant.id,
        order_ref=order.order_ref,
        order_id=order.id,
        reference=f"OW-{merchant.code}-{order.order_ref}",
        carrier=carrier,
        service=f"{carrier}_home",
        status=status.value,
        tracking_number=tracking_number,
        price_eur=Decimal("12.34"),
        request_hash="h" * 64,
        attempts=1,
    )
    session.add(shipment)
    session.flush()
    return shipment


@pytest.fixture
def seeded(session_factory):
    with session_factory() as session:
        merchant_a = Merchant(code="A", name="Merchant A", api_key_hash="a" * 64)
        merchant_b = Merchant(code="B", name="Merchant B", api_key_hash="b" * 64)
        session.add_all([merchant_a, merchant_b])
        session.flush()

        for order_ref in (
            "A-CANCELLED",
            "A-CREATED-COL-1",
            "A-CREATED-COL-2",
            "A-CREATED-MR",
            "A-FAILED",
            "A-NO-SHIPMENT",
        ):
            add_order(session, merchant_a.id, order_ref)
        add_shipment(
            session,
            merchant_a,
            "A-CANCELLED",
            status=ShipmentStatus.CANCELLED,
            tracking_number="TRACK-CANCELLED-A",
        )
        add_shipment(
            session,
            merchant_a,
            "A-CREATED-COL-1",
            status=ShipmentStatus.CREATED,
            tracking_number="6A-COL-111",
        )
        add_shipment(
            session,
            merchant_a,
            "A-CREATED-COL-2",
            status=ShipmentStatus.CREATED,
            tracking_number="6A-COL-222",
        )
        add_shipment(
            session,
            merchant_a,
            "A-CREATED-MR",
            status=ShipmentStatus.CREATED,
            carrier="mondial_relay",
            tracking_number="MR-333",
        )
        add_shipment(
            session,
            merchant_a,
            "A-FAILED",
            status=ShipmentStatus.FAILED,
        )

        add_order(session, merchant_b.id, "B-CANCELLED")
        add_shipment(
            session,
            merchant_b,
            "B-CANCELLED",
            status=ShipmentStatus.CANCELLED,
            tracking_number="TRACK-CANCELLED-B",
        )
        session.commit()


def shipment_refs(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["order_ref"] for item in response.json()["items"]]


def test_list_filters_by_status_including_cancelled(client, seeded) -> None:
    cancelled = client.get(
        "/shipments",
        params={"merchant_code": "A", "status": "cancelled"},
        headers=HEADERS_A,
    )
    assert shipment_refs(cancelled) == ["A-CANCELLED"]
    assert cancelled.json()["total"] == 1

    created = client.get(
        "/shipments",
        params={"merchant_code": "A", "status": "created"},
        headers=HEADERS_A,
    )
    assert set(shipment_refs(created)) == {
        "A-CREATED-COL-1",
        "A-CREATED-COL-2",
        "A-CREATED-MR",
    }
    assert created.json()["total"] == 3

    failed = client.get(
        "/shipments",
        params={"merchant_code": "A", "status": "failed"},
        headers=HEADERS_A,
    )
    assert shipment_refs(failed) == ["A-FAILED"]


def test_list_filters_by_carrier(client, seeded) -> None:
    colissimo = client.get(
        "/shipments",
        params={"merchant_code": "A", "carrier": "colissimo"},
        headers=HEADERS_A,
    )
    assert set(shipment_refs(colissimo)) == {
        "A-CANCELLED",
        "A-CREATED-COL-1",
        "A-CREATED-COL-2",
        "A-FAILED",
    }
    assert colissimo.json()["total"] == 4

    mondial = client.get(
        "/shipments",
        params={"merchant_code": "A", "carrier": "mondial_relay"},
        headers=HEADERS_A,
    )
    assert shipment_refs(mondial) == ["A-CREATED-MR"]
    assert mondial.json()["total"] == 1


def test_list_searches_tracking_number_order_ref_and_reference(client, seeded) -> None:
    by_tracking = client.get(
        "/shipments",
        params={"merchant_code": "A", "q": "COL-222"},
        headers=HEADERS_A,
    )
    assert shipment_refs(by_tracking) == ["A-CREATED-COL-2"]

    by_order = client.get(
        "/shipments",
        params={"merchant_code": "A", "q": "a-created-mr"},
        headers=HEADERS_A,
    )
    assert shipment_refs(by_order) == ["A-CREATED-MR"]

    by_reference = client.get(
        "/shipments",
        params={"merchant_code": "A", "q": "OW-A-A-FAILED"},
        headers=HEADERS_A,
    )
    assert shipment_refs(by_reference) == ["A-FAILED"]


def test_list_paginates_with_total(client, seeded) -> None:
    pages = []
    for page in (1, 2, 3):
        response = client.get(
            "/shipments",
            params={"merchant_code": "A", "page": page, "page_size": 2},
            headers=HEADERS_A,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == 5
        assert body["page"] == page
        assert body["page_size"] == 2
        pages.append(body["items"])

    assert [len(items) for items in pages] == [2, 2, 1]
    items = [item for page_items in pages for item in page_items]
    assert len({item["id"] for item in items}) == 5
    ids = [item["id"] for item in items]
    assert ids == sorted(ids, reverse=True)
    assert all(item["alternatives"] == [] for item in items)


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


def test_unknown_merchant_returns_an_empty_page(client, seeded) -> None:
    response = client.get(
        "/shipments",
        params={"merchant_code": "NOPE"},
        headers=operator_headers(),
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"items": [], "total": 0, "page": 1, "page_size": 20}


def test_api_key_cannot_list_another_merchant(client, seeded) -> None:
    response = client.get(
        "/shipments",
        params={"merchant_code": "A"},
        headers=HEADERS_B,
    )

    assert response.status_code == 403, response.text
    assert response.json()["code"] == "forbidden"


def test_list_only_contains_own_merchant_rows(client, seeded) -> None:
    response = client.get(
        "/shipments",
        params={"merchant_code": "B"},
        headers=HEADERS_B,
    )

    assert shipment_refs(response) == ["B-CANCELLED"]
    assert response.json()["total"] == 1


def test_cancelled_total_matches_dashboard_by_status(client, seeded) -> None:
    summary = client.get("/dashboard/summary", headers=HEADERS_A)
    assert summary.status_code == 200, summary.text
    by_status = {item["status"]: item["count"] for item in summary.json()["by_status"]}

    cancelled = client.get(
        "/shipments",
        params={"merchant_code": "A", "status": "cancelled"},
        headers=HEADERS_A,
    )

    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["total"] == by_status["cancelled"] == 1


def test_orders_carrier_filter_matches_dashboard_by_carrier(client, seeded) -> None:
    summary = client.get("/dashboard/summary", headers=HEADERS_A)
    assert summary.status_code == 200, summary.text
    by_carrier = {item["carrier"]: item["count"] for item in summary.json()["by_carrier"]}

    colissimo = client.get(
        "/orders",
        params={"merchant_code": "A", "status": "created", "carrier": "colissimo"},
        headers=HEADERS_A,
    )
    assert colissimo.status_code == 200, colissimo.text
    body = colissimo.json()
    assert body["total"] == by_carrier["colissimo"] == 2
    assert {item["order_ref"] for item in body["items"]} == {
        "A-CREATED-COL-1",
        "A-CREATED-COL-2",
    }

    mondial = client.get(
        "/orders",
        params={"merchant_code": "A", "status": "created", "carrier": "mondial_relay"},
        headers=HEADERS_A,
    )
    assert mondial.status_code == 200, mondial.text
    assert mondial.json()["total"] == by_carrier["mondial_relay"] == 1
    assert [item["order_ref"] for item in mondial.json()["items"]] == ["A-CREATED-MR"]

    # Unowned orders and orders whose active shipment is cancelled stay out.
    none_for_carrier = client.get(
        "/orders",
        params={"merchant_code": "A", "carrier": "colissimo"},
        headers=HEADERS_A,
    )
    assert none_for_carrier.status_code == 200, none_for_carrier.text
    assert {item["order_ref"] for item in none_for_carrier.json()["items"]} == {
        "A-CREATED-COL-1",
        "A-CREATED-COL-2",
        "A-FAILED",
    }
