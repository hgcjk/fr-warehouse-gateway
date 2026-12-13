"""Tracking poller against PostgreSQL and the La Poste Suivi mock.

Like the T003/T004 tests these use ``pg_engine`` with their own sessionmaker and
TRUNCATE the touched tables, because the poller commits every shipment itself.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import sessionmaker

from app.carriers.errors import RetryableError
from app.carriers.laposte_suivi import LaPosteSuiviClient
from app.models import Merchant, Shipment, ShipmentStatus, TrackingEvent
from app.tracking.poller import TrackingPoller
from app.tracking.status_map import TrackingStatus
from mock_services import mock_transport
from mock_services.laposte_suivi import LaPosteSuiviMock

pytestmark = pytest.mark.pg

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
IN_TRANSIT = "6A00000000001"
DELIVERY_FAILED = "6A00000000002"
DELIVERED = "6A00000000003"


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


def add_shipment(
    session_factory,
    merchant_id: int,
    *,
    order_ref: str,
    tracking_number: str,
    status: ShipmentStatus = ShipmentStatus.CREATED,
    tracking_status: str | None = None,
    last_polled_at: datetime | None = None,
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
            last_polled_at=last_polled_at,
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


def test_polls_due_shipments_and_stores_events(session_factory, merchant_id, laposte):
    first = add_shipment(
        session_factory, merchant_id, order_ref="POLL-1", tracking_number=IN_TRANSIT
    )
    second = add_shipment(
        session_factory,
        merchant_id,
        order_ref="POLL-2",
        tracking_number=DELIVERY_FAILED,
    )
    poller = TrackingPoller(session_factory, laposte, clock=lambda: NOW)

    stats = poller.run_once()

    assert stats.checked == 2
    assert stats.new_events == 7  # 3 in-transit events + 4 delivery-failed events
    assert stats.errors == 0
    assert event_count(session_factory, first) == 3
    assert event_count(session_factory, second) == 4

    with session_factory() as session:
        first_shipment = session.get(Shipment, first)
        second_shipment = session.get(Shipment, second)
        assert first_shipment is not None and second_shipment is not None
        assert first_shipment.tracking_status == TrackingStatus.IN_TRANSIT.value
        assert second_shipment.tracking_status == TrackingStatus.DELIVERY_FAILED.value
        assert first_shipment.last_polled_at == NOW
        assert second_shipment.last_polled_at == NOW

        events = session.scalars(
            select(TrackingEvent)
            .where(TrackingEvent.shipment_id == first)
            .order_by(TrackingEvent.occurred_at)
        ).all()
        assert [event.carrier_code for event in events] == ["DR1", "PC1", "ET1"]
        assert [event.status for event in events] == [
            TrackingStatus.LABEL_CREATED.value,
            TrackingStatus.PICKED_UP.value,
            TrackingStatus.IN_TRANSIT.value,
        ]


def test_second_run_does_not_duplicate_and_skips_not_due(session_factory, merchant_id, mock):
    first = add_shipment(
        session_factory, merchant_id, order_ref="POLL-REPEAT-1", tracking_number=IN_TRANSIT
    )
    second = add_shipment(
        session_factory,
        merchant_id,
        order_ref="POLL-REPEAT-2",
        tracking_number=DELIVERY_FAILED,
    )
    third = add_shipment(
        session_factory,
        merchant_id,
        order_ref="POLL-REPEAT-3",
        tracking_number=DELIVERED,
        tracking_status=TrackingStatus.IN_TRANSIT.value,
        last_polled_at=NOW.replace(hour=11, minute=30),
    )
    with httpx.Client(transport=mock_transport(mock.handle)) as http_client:
        client = LaPosteSuiviClient(http_client, "http://laposte.mock", "test-key")
        poller = TrackingPoller(session_factory, client, clock=lambda: NOW)

        first_stats = poller.run_once()
        calls_after_first = mock.calls
        second_stats = poller.run_once()

    assert first_stats.checked == 2
    assert first_stats.new_events == 7
    assert calls_after_first == 2
    assert second_stats.checked == 0
    assert second_stats.new_events == 0
    assert mock.calls == calls_after_first
    assert event_count(session_factory, first) == 3
    assert event_count(session_factory, second) == 4
    assert event_count(session_factory, third) == 0


def test_final_shipments_are_never_polled(session_factory, merchant_id, laposte, mock):
    shipment_id = add_shipment(
        session_factory,
        merchant_id,
        order_ref="POLL-FINAL-1",
        tracking_number=DELIVERED,
        tracking_status=TrackingStatus.DELIVERED.value,
    )
    poller = TrackingPoller(session_factory, laposte, clock=lambda: NOW)

    stats = poller.run_once()

    assert stats.checked == 0
    assert mock.calls == 0
    assert event_count(session_factory, shipment_id) == 0
    with session_factory() as session:
        shipment = session.get(Shipment, shipment_id)
        assert shipment is not None
        assert shipment.last_polled_at is None


class FlakyClient:
    """Fail one tracking number and delegate every other one to the real client."""

    def __init__(self, inner: LaPosteSuiviClient, failing: set[str]) -> None:
        self.inner = inner
        self.failing = failing
        self.calls: list[str] = []

    def track(self, id_ship: str) -> Any:
        self.calls.append(id_ship)
        if id_ship in self.failing:
            raise RetryableError("laposte_suivi", "503")
        return self.inner.track(id_ship)


def test_one_carrier_error_does_not_stop_the_other_shipment(
    session_factory, merchant_id, laposte
):
    first = add_shipment(
        session_factory, merchant_id, order_ref="POLL-ERROR-1", tracking_number=IN_TRANSIT
    )
    second = add_shipment(
        session_factory,
        merchant_id,
        order_ref="POLL-ERROR-2",
        tracking_number=DELIVERY_FAILED,
    )
    client = FlakyClient(laposte, {DELIVERY_FAILED})
    poller = TrackingPoller(session_factory, client, clock=lambda: NOW)

    stats = poller.run_once()

    assert stats.checked == 2
    assert stats.new_events == 3
    assert stats.errors == 1
    assert sorted(client.calls) == [IN_TRANSIT, DELIVERY_FAILED]
    assert event_count(session_factory, first) == 3
    assert event_count(session_factory, second) == 0
    with session_factory() as session:
        first_shipment = session.get(Shipment, first)
        second_shipment = session.get(Shipment, second)
        assert first_shipment is not None and second_shipment is not None
        assert first_shipment.tracking_status == TrackingStatus.IN_TRANSIT.value
        assert second_shipment.tracking_status is None
        # The failed shipment is still marked polled so the next run does not retry it.
        assert second_shipment.last_polled_at == NOW
