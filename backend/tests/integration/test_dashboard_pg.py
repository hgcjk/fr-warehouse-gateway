"""Dashboard summary against PostgreSQL: counts, grouping and merchant scoping (T017)."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.core.security import encode_jwt
from app.db.session import get_session
from app.main import app
from app.models import Alert, Merchant, Order, Shipment, ShipmentStatus
from app.tracking.rules import AlertType

pytestmark = [pytest.mark.pg, pytest.mark.real_auth]

PARIS = ZoneInfo("Europe/Paris")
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
    order: Order,
    *,
    status: ShipmentStatus,
    carrier: str = "colissimo",
    updated_at: datetime | None = None,
    tracking_status: str | None = None,
) -> Shipment:
    shipment = Shipment(
        merchant_id=merchant.id,
        order_ref=order.order_ref,
        order_id=order.id,
        reference=f"OW-{merchant.code}-{order.order_ref}",
        carrier=carrier,
        service=f"{carrier}_home",
        status=status.value,
        tracking_number=f"TRACK-{merchant.code}-{order.order_ref}",
        tracking_status=tracking_status,
        price_eur=Decimal("12.34"),
        request_hash="h" * 64,
        attempts=1,
    )
    if updated_at is not None:
        shipment.updated_at = updated_at
    session.add(shipment)
    session.flush()
    return shipment


def add_alert(session, shipment: Shipment, state: str = "open") -> Alert:
    alert = Alert(
        shipment_id=shipment.id,
        alert_type=AlertType.STALE.value,
        state=state,
        detail="测试告警",
    )
    session.add(alert)
    session.flush()
    return alert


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


@pytest.fixture
def seeded(session_factory):
    # Just after / just before the current Paris midnight: shipped_today must use
    # the Paris day boundary, not the UTC one.
    today_start = datetime.combine(datetime.now(PARIS).date(), time.min, tzinfo=PARIS)
    today_early = (today_start + timedelta(minutes=30)).astimezone(UTC)
    yesterday_late = (today_start - timedelta(minutes=30)).astimezone(UTC)

    with session_factory() as session:
        merchant_a = Merchant(code="A", name="Merchant A", api_key_hash="a" * 64)
        merchant_b = Merchant(code="B", name="Merchant B", api_key_hash="b" * 64)
        session.add_all([merchant_a, merchant_b])
        session.flush()

        a_created_today = add_shipment(
            session,
            merchant_a,
            add_order(session, merchant_a.id, "A-CREATED-TODAY"),
            status=ShipmentStatus.CREATED,
            updated_at=today_early,
            tracking_status="delivered",
        )
        # Created yesterday evening in Paris: must not count as shipped today even
        # though its UTC timestamp may still be "today".
        add_shipment(
            session,
            merchant_a,
            add_order(session, merchant_a.id, "A-CREATED-YESTERDAY"),
            status=ShipmentStatus.CREATED,
            updated_at=yesterday_late,
            tracking_status="in_transit",
        )
        a_created_mr = add_shipment(
            session,
            merchant_a,
            add_order(session, merchant_a.id, "A-CREATED-MR"),
            status=ShipmentStatus.CREATED,
            carrier="mondial_relay",
            updated_at=today_early,
            tracking_status="delivered",
        )
        a_failed = add_shipment(
            session,
            merchant_a,
            add_order(session, merchant_a.id, "A-FAILED"),
            status=ShipmentStatus.FAILED,
        )
        a_unknown = add_shipment(
            session,
            merchant_a,
            add_order(session, merchant_a.id, "A-UNKNOWN"),
            status=ShipmentStatus.UNKNOWN,
        )
        add_order(session, merchant_a.id, "A-PENDING-1")
        add_order(session, merchant_a.id, "A-PENDING-2")

        b_created = add_shipment(
            session,
            merchant_b,
            add_order(session, merchant_b.id, "B-CREATED"),
            status=ShipmentStatus.CREATED,
            updated_at=today_early,
            tracking_status="delivered",
        )
        add_shipment(
            session,
            merchant_b,
            add_order(session, merchant_b.id, "B-FAILED"),
            status=ShipmentStatus.FAILED,
        )
        add_order(session, merchant_b.id, "B-PENDING")

        add_alert(session, a_created_today)
        add_alert(session, a_failed)
        add_alert(session, a_unknown, state="resolved")
        add_alert(session, b_created)
        session.commit()

        return {
            "merchant_a": merchant_a.id,
            "merchant_b": merchant_b.id,
            "a_created_mr": a_created_mr.id,
        }


def counts(items: list[dict], key: str) -> dict[str, int]:
    return {item[key]: item["count"] for item in items}


def test_api_key_summary_is_scoped_to_its_own_merchant(seeded, client) -> None:
    response = client.get("/dashboard/summary", headers=HEADERS_A)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["pending_orders"] == 2
    assert body["shipped_today"] == 2
    assert body["failed_shipments"] == 1
    assert body["unknown_shipments"] == 1
    assert body["open_alerts"] == 2
    assert counts(body["by_status"], "status") == {"created": 3, "failed": 1, "unknown": 1}
    assert counts(body["by_carrier"], "carrier") == {"colissimo": 2, "mondial_relay": 1}
    assert counts(body["by_tracking_status"], "status") == {
        "delivered": 2,
        "in_transit": 1,
    }
    assert body["generated_at"]


def test_api_key_cannot_ask_for_another_merchant(seeded, client) -> None:
    forbidden = client.get(
        "/dashboard/summary", params={"merchant_code": "B"}, headers=HEADERS_A
    )
    assert forbidden.status_code == 403, forbidden.text
    assert forbidden.json()["code"] == "forbidden"

    own = client.get(
        "/dashboard/summary", params={"merchant_code": "A"}, headers=HEADERS_A
    )
    assert own.status_code == 200, own.text
    assert own.json()["pending_orders"] == 2
    assert own.json()["shipped_today"] == 2


def test_operator_sees_all_merchants_and_can_filter(seeded, client) -> None:
    headers = token_headers("operator")
    whole = client.get("/dashboard/summary", headers=headers)

    assert whole.status_code == 200, whole.text
    body = whole.json()
    assert body["pending_orders"] == 3
    assert body["shipped_today"] == 3
    assert body["failed_shipments"] == 2
    assert body["unknown_shipments"] == 1
    assert body["open_alerts"] == 3
    assert counts(body["by_status"], "status") == {"created": 4, "failed": 2, "unknown": 1}
    assert counts(body["by_carrier"], "carrier") == {"colissimo": 3, "mondial_relay": 1}
    assert counts(body["by_tracking_status"], "status") == {
        "delivered": 3,
        "in_transit": 1,
    }

    only_b = client.get(
        "/dashboard/summary", params={"merchant_code": "B"}, headers=headers
    )
    assert only_b.status_code == 200, only_b.text
    b_body = only_b.json()
    assert b_body["pending_orders"] == 1
    assert b_body["shipped_today"] == 1
    assert b_body["failed_shipments"] == 1
    assert b_body["unknown_shipments"] == 0
    assert b_body["open_alerts"] == 1
    assert counts(b_body["by_status"], "status") == {"created": 1, "failed": 1}
    assert counts(b_body["by_carrier"], "carrier") == {"colissimo": 1}
    assert counts(b_body["by_tracking_status"], "status") == {"delivered": 1}


def test_viewer_can_read_the_summary(seeded, client) -> None:
    response = client.get("/dashboard/summary", headers=token_headers("viewer"))

    assert response.status_code == 200, response.text
    assert response.json()["pending_orders"] == 3
