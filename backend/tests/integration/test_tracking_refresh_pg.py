"""Manual tracking refresh against PostgreSQL and the La Poste Suivi mock (T019)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_tracking_poller
from app.carriers.laposte_suivi import LaPosteSuiviClient
from app.carriers.ratelimit import TokenBucket
from app.config import settings
from app.core.security import encode_jwt
from app.db.session import get_session
from app.main import app
from app.models import Alert, Merchant, Shipment, ShipmentStatus, TrackingEvent
from app.tracking.poller import TrackingPoller
from mock_services import mock_transport
from mock_services.laposte_suivi import LaPosteSuiviMock

pytestmark = [pytest.mark.pg, pytest.mark.real_auth]

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
DELIVERY_FAILED = "6A00000000002"
IN_TRANSIT = "6A00000000001"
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
def mock() -> LaPosteSuiviMock:
    return LaPosteSuiviMock()


@pytest.fixture
def poller(session_factory, mock):
    with httpx.Client(transport=mock_transport(mock.handle)) as http_client:
        client = LaPosteSuiviClient(
            http_client,
            "http://laposte.mock",
            "test-okapi-key",
            limiter=TokenBucket(1000.0, 100, carrier="laposte_suivi"),
        )
        yield TrackingPoller(session_factory, client, clock=lambda: NOW)


@pytest.fixture
def client(session_factory, poller):
    def override_get_session():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_tracking_poller] = lambda: poller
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


def add_shipment(
    session_factory,
    merchant_id: int,
    *,
    order_ref: str,
    tracking_number: str | None,
    status: ShipmentStatus = ShipmentStatus.CREATED,
) -> int:
    with session_factory() as session:
        shipment = Shipment(
            merchant_id=merchant_id,
            order_ref=order_ref,
            reference=f"REF-{order_ref}",
            carrier="colissimo",
            service="colissimo_home",
            status=status.value,
            tracking_number=tracking_number,
            request_hash="h" * 64,
            attempts=0,
        )
        session.add(shipment)
        session.commit()
        return shipment.id


def event_count(session_factory, shipment_id: int) -> int:
    with session_factory() as session:
        return session.scalar(
            select(func.count())
            .select_from(TrackingEvent)
            .where(TrackingEvent.shipment_id == shipment_id)
        )


def test_refresh_stores_events_and_opens_the_delivery_failed_alert(
    client, session_factory, merchant_ids, mock
) -> None:
    shipment_id = add_shipment(
        session_factory,
        merchant_ids["A"],
        order_ref="REFRESH-1",
        tracking_number=DELIVERY_FAILED,
    )

    response = client.post(
        f"/shipments/{shipment_id}/tracking/refresh",
        headers=HEADERS_A,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["shipment_id"] == shipment_id
    assert body["tracking_number"] == DELIVERY_FAILED
    assert body["tracking_status"] == "delivery_failed"
    assert body["last_polled_at"] is not None
    assert len(body["events"]) == 4
    assert mock.calls == 1
    assert event_count(session_factory, shipment_id) == 4

    with session_factory() as session:
        alerts = session.scalars(
            select(Alert).where(Alert.shipment_id == shipment_id)
        ).all()
        assert len(alerts) == 1
        assert alerts[0].alert_type == "delivery_failed"
        assert alerts[0].state == "open"
        assert alerts[0].detail.startswith("派送失败：")

    # The ordinary timeline endpoint returns exactly the refreshed data.
    fetched = client.get(f"/shipments/{shipment_id}/tracking", headers=HEADERS_A)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["events"] == body["events"]


def test_second_refresh_within_30_seconds_does_not_call_the_carrier(
    client, session_factory, merchant_ids, mock
) -> None:
    shipment_id = add_shipment(
        session_factory,
        merchant_ids["A"],
        order_ref="REFRESH-2",
        tracking_number=IN_TRANSIT,
    )

    first = client.post(
        f"/shipments/{shipment_id}/tracking/refresh",
        headers=HEADERS_A,
    )
    assert first.status_code == 200, first.text
    assert mock.calls == 1

    second = client.post(
        f"/shipments/{shipment_id}/tracking/refresh",
        headers=HEADERS_A,
    )

    assert second.status_code == 200, second.text
    assert mock.calls == 1
    assert second.json()["events"] == first.json()["events"]
    assert second.json()["last_polled_at"] == first.json()["last_polled_at"]


@pytest.mark.parametrize(
    ("status", "tracking_number"),
    [
        (ShipmentStatus.FAILED, IN_TRANSIT),
        (ShipmentStatus.UNKNOWN, IN_TRANSIT),
        (ShipmentStatus.CREATED, None),
    ],
)
def test_untrackable_shipment_is_a_409(
    client, session_factory, merchant_ids, mock, status, tracking_number
) -> None:
    shipment_id = add_shipment(
        session_factory,
        merchant_ids["A"],
        order_ref=f"REFRESH-NOT-{status.value}",
        tracking_number=tracking_number,
        status=status,
    )

    response = client.post(
        f"/shipments/{shipment_id}/tracking/refresh",
        headers=HEADERS_A,
    )

    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "not_trackable"
    assert body["details"] is None
    assert mock.calls == 0


def test_another_merchant_shipment_is_a_404(
    client, session_factory, merchant_ids, mock
) -> None:
    shipment_id = add_shipment(
        session_factory,
        merchant_ids["B"],
        order_ref="REFRESH-B",
        tracking_number=IN_TRANSIT,
    )

    response = client.post(
        f"/shipments/{shipment_id}/tracking/refresh",
        headers=HEADERS_A,
    )

    assert response.status_code == 404, response.text
    assert response.json()["code"] == "shipment_not_found"
    assert mock.calls == 0

    own = client.post(
        f"/shipments/{shipment_id}/tracking/refresh",
        headers=HEADERS_B,
    )
    assert own.status_code == 200, own.text
    assert mock.calls == 1


def test_exhausted_token_bucket_returns_429_with_retry_after(
    client, session_factory, merchant_ids, mock
) -> None:
    shipment_id = add_shipment(
        session_factory,
        merchant_ids["A"],
        order_ref="REFRESH-RATE-LIMITED",
        tracking_number=IN_TRANSIT,
    )
    bucket = TokenBucket(0.001, 1, carrier="laposte_suivi")
    bucket.acquire()  # Consume the only token: the next wait is far beyond 2 s.

    with httpx.Client(transport=mock_transport(mock.handle)) as http_client:
        limited_client = LaPosteSuiviClient(
            http_client,
            "http://laposte.mock",
            "test-okapi-key",
            limiter=bucket,
        )
        limited_poller = TrackingPoller(
            session_factory, limited_client, clock=lambda: NOW
        )
        app.dependency_overrides[get_tracking_poller] = lambda: limited_poller
        response = client.post(
            f"/shipments/{shipment_id}/tracking/refresh",
            headers=HEADERS_A,
        )

    assert response.status_code == 429, response.text
    assert response.json()["code"] == "rate_limited"
    assert int(response.headers["Retry-After"]) >= 1
    assert mock.calls == 0
    assert event_count(session_factory, shipment_id) == 0


def test_operator_jwt_can_refresh_any_shipment(
    client, session_factory, merchant_ids, mock
) -> None:
    shipment_id = add_shipment(
        session_factory,
        merchant_ids["B"],
        order_ref="REFRESH-JWT",
        tracking_number=IN_TRANSIT,
    )

    response = client.post(
        f"/shipments/{shipment_id}/tracking/refresh",
        headers=operator_headers(),
    )

    assert response.status_code == 200, response.text
    assert response.json()["tracking_status"] == "in_transit"
    assert mock.calls == 1
