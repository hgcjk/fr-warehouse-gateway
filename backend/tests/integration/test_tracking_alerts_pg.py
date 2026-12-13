"""Alert rules, alert sync, poller integration and the tracking/alerts APIs (T009)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.carriers.laposte_suivi import LaPosteSuiviClient
from app.db.session import get_session
from app.main import app
from app.models import Alert, Merchant, Shipment, ShipmentStatus, TrackingEvent
from app.tracking.alerts import AlertChange, AlertEvaluator, load_snapshot, sync_alerts
from app.tracking.poller import TrackingPoller
from app.tracking.rules import AlertType, evaluate
from app.tracking.status_map import TrackingStatus
from mock_services import mock_transport
from mock_services.laposte_suivi import LaPosteSuiviMock

pytestmark = pytest.mark.pg

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
DELIVERY_FAILED_TRACKING = "6A00000000002"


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


@pytest.fixture
def merchant_id(session_factory) -> int:
    with session_factory() as session:
        merchant = Merchant(code="DEMO", name="Demo shop", api_key_hash="x" * 64)
        session.add(merchant)
        session.commit()
        return merchant.id


@pytest.fixture
def mock() -> LaPosteSuiviMock:
    return LaPosteSuiviMock()


@pytest.fixture
def laposte(mock):
    with httpx.Client(transport=mock_transport(mock.handle)) as http_client:
        yield LaPosteSuiviClient(http_client, "http://laposte.mock", "test-okapi-key")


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


def add_shipment(
    session_factory,
    merchant_id: int,
    *,
    order_ref: str,
    tracking_number: str | None = None,
    status: ShipmentStatus = ShipmentStatus.CREATED,
    tracking_status: str | None = None,
    created_at: datetime = NOW,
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
            tracking_status=tracking_status,
            created_at=created_at,
        )
        session.add(shipment)
        session.commit()
        return shipment.id


def add_alert(
    session_factory,
    shipment_id: int,
    alert_type: AlertType,
    *,
    state: str = "open",
    detail: str = "测试告警",
    opened_at: datetime = NOW,
    resolved_at: datetime | None = None,
) -> int:
    with session_factory() as session:
        alert = Alert(
            shipment_id=shipment_id,
            alert_type=alert_type.value,
            state=state,
            detail=detail,
            opened_at=opened_at,
            resolved_at=resolved_at,
        )
        session.add(alert)
        session.commit()
        return alert.id


def add_event(
    session_factory,
    shipment_id: int,
    occurred_at: datetime,
    code: str,
    status: TrackingStatus,
    label: str,
) -> None:
    with session_factory() as session:
        session.add(
            TrackingEvent(
                shipment_id=shipment_id,
                occurred_at=occurred_at,
                carrier_code=code,
                status=status.value,
                label=label,
            )
        )
        session.commit()


def set_tracking_status(session_factory, shipment_id: int, status: str) -> None:
    with session_factory() as session:
        shipment = session.get(Shipment, shipment_id)
        assert shipment is not None
        shipment.tracking_status = status
        session.commit()


def sync_now(session_factory, shipment_id: int, now: datetime = NOW) -> list[AlertChange]:
    with session_factory() as session:
        snapshot = load_snapshot(session, shipment_id)
        assert snapshot is not None
        results = evaluate(snapshot, now, stale_business_days=3)
        changes = sync_alerts(session, snapshot, results, now)
        session.commit()
        return changes


def alerts_for(session_factory, shipment_id: int) -> list[Alert]:
    with session_factory() as session:
        return list(
            session.scalars(
                select(Alert)
                .where(Alert.shipment_id == shipment_id)
                .order_by(Alert.id)
            ).all()
        )


def test_sync_alerts_opens_once_resolves_and_reopens(session_factory, merchant_id):
    shipment_id = add_shipment(
        session_factory,
        merchant_id,
        order_ref="ALERT-1",
        tracking_status=AlertType.DELIVERY_FAILED.value,
    )

    first = sync_now(session_factory, shipment_id)
    assert first == [AlertChange(shipment_id, AlertType.DELIVERY_FAILED, "opened")]
    rows = alerts_for(session_factory, shipment_id)
    assert len(rows) == 1
    assert rows[0].state == "open"
    assert rows[0].detail.startswith("派送失败：")
    assert rows[0].resolved_at is None

    second = sync_now(session_factory, shipment_id, NOW + timedelta(hours=1))
    assert second == []
    assert len(alerts_for(session_factory, shipment_id)) == 1

    set_tracking_status(session_factory, shipment_id, TrackingStatus.IN_TRANSIT.value)
    resolved = sync_now(session_factory, shipment_id, NOW + timedelta(hours=2))
    assert resolved == [AlertChange(shipment_id, AlertType.DELIVERY_FAILED, "resolved")]
    rows = alerts_for(session_factory, shipment_id)
    assert len(rows) == 1
    assert rows[0].state == "resolved"
    assert rows[0].resolved_at == NOW + timedelta(hours=2)

    set_tracking_status(session_factory, shipment_id, TrackingStatus.DELIVERY_FAILED.value)
    reopened = sync_now(session_factory, shipment_id, NOW + timedelta(hours=3))
    assert reopened == [AlertChange(shipment_id, AlertType.DELIVERY_FAILED, "reopened")]
    rows = alerts_for(session_factory, shipment_id)
    assert len(rows) == 1
    assert rows[0].state == "open"
    assert rows[0].opened_at == NOW + timedelta(hours=3)
    assert rows[0].resolved_at is None


def test_poller_opens_delivery_failed_alert(session_factory, merchant_id, laposte):
    shipment_id = add_shipment(
        session_factory,
        merchant_id,
        order_ref="POLL-ALERT-1",
        tracking_number=DELIVERY_FAILED_TRACKING,
    )
    poller = TrackingPoller(session_factory, laposte, clock=lambda: NOW)

    stats = poller.run_once()

    assert stats.checked == 1
    assert stats.new_events == 4
    assert stats.errors == 0
    rows = alerts_for(session_factory, shipment_id)
    assert len(rows) == 1
    assert rows[0].alert_type == AlertType.DELIVERY_FAILED.value
    assert rows[0].state == "open"
    assert rows[0].detail.startswith("派送失败：")


def test_evaluator_opens_stale_alert_once(session_factory, merchant_id):
    shipment_id = add_shipment(
        session_factory,
        merchant_id,
        order_ref="STALE-1",
        tracking_status=TrackingStatus.IN_TRANSIT.value,
        created_at=NOW - timedelta(days=10),
    )
    evaluator = AlertEvaluator(
        session_factory,
        stale_business_days=3,
        clock=lambda: NOW,
    )

    changes = evaluator.run_once()

    assert changes == [AlertChange(shipment_id, AlertType.STALE, "opened")]
    rows = alerts_for(session_factory, shipment_id)
    assert len(rows) == 1
    assert rows[0].alert_type == AlertType.STALE.value
    assert "个工作日没有新轨迹" in rows[0].detail
    assert "暂无轨迹" in rows[0].detail
    assert evaluator.run_once() == []


def test_list_alerts_filters_sorts_and_paginates(client, merchant_id, session_factory):
    first = add_shipment(
        session_factory,
        merchant_id,
        order_ref="ALERT-LIST-1",
        tracking_number="6A00000000001",
    )
    second = add_shipment(
        session_factory,
        merchant_id,
        order_ref="ALERT-LIST-2",
        tracking_number="6A00000000002",
    )
    add_alert(
        session_factory,
        first,
        AlertType.STALE,
        detail="旧告警",
        opened_at=NOW - timedelta(hours=2),
    )
    delivery_alert = add_alert(
        session_factory,
        second,
        AlertType.DELIVERY_FAILED,
        detail="派送失败",
        opened_at=NOW - timedelta(hours=1),
    )
    add_alert(
        session_factory,
        first,
        AlertType.RETURNED,
        state="resolved",
        detail="已解决",
        opened_at=NOW - timedelta(hours=3),
        resolved_at=NOW - timedelta(hours=1),
    )

    response = client.get("/alerts", params={"state": "open"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 2
    assert [item["alert_type"] for item in body["items"]] == ["delivery_failed", "stale"]
    assert body["items"][0]["order_ref"] == "ALERT-LIST-2"
    assert body["items"][0]["tracking_number"] == "6A00000000002"
    assert body["items"][0]["resolved_at"] is None

    response = client.get("/alerts", params={"alert_type": "delivery_failed"})
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == [delivery_alert]

    response = client.get("/alerts", params={"alert_type": ""})
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 3

    response = client.get("/alerts", params={"state": "resolved"})
    assert response.status_code == 200, response.text
    resolved_items = response.json()["items"]
    assert [item["alert_type"] for item in resolved_items] == ["returned"]

    first_page = client.get("/alerts", params={"page": 1, "page_size": 2}).json()
    second_page = client.get("/alerts", params={"page": 2, "page_size": 2}).json()
    assert first_page["total"] == second_page["total"] == 3
    assert first_page["page_size"] == 2
    assert len(first_page["items"]) == 2
    assert len(second_page["items"]) == 1
    ids = [item["id"] for item in first_page["items"] + second_page["items"]]
    assert len(set(ids)) == 3


def test_resolve_alert_endpoint_is_idempotent(client, merchant_id, session_factory):
    shipment_id = add_shipment(
        session_factory,
        merchant_id,
        order_ref="ALERT-RESOLVE",
        tracking_number="6A00000000002",
    )
    alert_id = add_alert(
        session_factory,
        shipment_id,
        AlertType.DELIVERY_FAILED,
        detail="派送失败：地址错误",
    )

    response = client.post(f"/alerts/{alert_id}/resolve")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == alert_id
    assert body["state"] == "resolved"
    assert body["resolved_at"] is not None
    assert body["opened_at"] is not None
    assert body["order_ref"] == "ALERT-RESOLVE"

    again = client.post(f"/alerts/{alert_id}/resolve")
    assert again.status_code == 200, again.text
    assert again.json() == body

    with session_factory() as session:
        alert = session.get(Alert, alert_id)
        assert alert is not None
        assert alert.state == "resolved"
        assert alert.resolved_at is not None

    missing = client.post("/alerts/999999/resolve")
    assert missing.status_code == 404
    assert missing.json()["code"] == "alert_not_found"
    assert missing.json()["details"] is None


def test_manually_resolved_alert_is_not_reopened(client, merchant_id, session_factory):
    shipment_id = add_shipment(
        session_factory,
        merchant_id,
        order_ref="ALERT-MANUAL-CLOSE",
        tracking_status=AlertType.DELIVERY_FAILED.value,
    )
    assert sync_now(session_factory, shipment_id) == [
        AlertChange(shipment_id, AlertType.DELIVERY_FAILED, "opened")
    ]
    alert_id = alerts_for(session_factory, shipment_id)[0].id

    response = client.post(f"/alerts/{alert_id}/resolve")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "resolved"
    assert body["detail"].startswith("[手动关闭] ")

    # The rule still holds, but a manual close is permanent.
    assert sync_now(session_factory, shipment_id, NOW + timedelta(hours=1)) == []
    rows = alerts_for(session_factory, shipment_id)
    assert len(rows) == 1
    assert rows[0].state == "resolved"
    assert rows[0].detail.startswith("[手动关闭] ")


def test_tracking_endpoint_returns_events_newest_first(client, merchant_id, session_factory):
    shipment_id = add_shipment(
        session_factory,
        merchant_id,
        order_ref="TRACK-1",
        tracking_number="6A00000000001",
        tracking_status=TrackingStatus.IN_TRANSIT.value,
    )
    add_event(
        session_factory,
        shipment_id,
        datetime(2026, 12, 14, 18, 5, tzinfo=UTC),
        "PC1",
        TrackingStatus.PICKED_UP,
        "Colis pris en charge",
    )
    add_event(
        session_factory,
        shipment_id,
        datetime(2026, 12, 14, 9, 12, tzinfo=UTC),
        "DR1",
        TrackingStatus.LABEL_CREATED,
        "Colis prêt à être expédié",
    )
    add_event(
        session_factory,
        shipment_id,
        datetime(2026, 12, 15, 6, 40, tzinfo=UTC),
        "ET1",
        TrackingStatus.IN_TRANSIT,
        "En cours d'acheminement",
    )

    response = client.get(f"/shipments/{shipment_id}/tracking")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["shipment_id"] == shipment_id
    assert body["tracking_number"] == "6A00000000001"
    assert body["tracking_status"] == TrackingStatus.IN_TRANSIT.value
    assert body["last_polled_at"] is None
    assert [event["code"] for event in body["events"]] == ["ET1", "PC1", "DR1"]
    newest = body["events"][0]
    assert set(newest) == {"occurred_at", "code", "status", "label"}
    assert newest["code"] == "ET1"
    assert newest["status"] == TrackingStatus.IN_TRANSIT.value
    assert newest["label"] == "En cours d'acheminement"
    assert datetime.fromisoformat(newest["occurred_at"]) == datetime(
        2026, 12, 15, 6, 40, tzinfo=UTC
    )


def test_tracking_endpoint_returns_unified_404(client, merchant_id):
    response = client.get("/shipments/999999/tracking")

    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "shipment_not_found"
    assert body["message"]
    assert body["details"] is None
