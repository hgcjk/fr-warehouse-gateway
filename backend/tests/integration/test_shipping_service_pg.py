"""Idempotent label creation against PostgreSQL (ADR 0002).

These tests need real concurrent connections and committed transactions, so they
use ``pg_engine`` with their own sessionmaker instead of the rolled-back
``pg_session`` fixture. They are skipped when PostgreSQL is unreachable.
"""

from __future__ import annotations

import threading
import time
from decimal import Decimal
from functools import partial

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import sessionmaker

from app.carriers.base import (
    Address,
    CarrierAdapter,
    Label,
    LabelRequest,
    PickupPoint,
    TrackingEvent,
)
from app.carriers.colissimo import ColissimoAdapter
from app.carriers.errors import LookupNotSupportedError, PermanentError, UnknownOutcomeError
from app.carriers.guarded import GuardedAdapter
from app.carriers.ratelimit import TokenBucket
from app.carriers.retry import call_with_retry
from app.models import Merchant, Shipment, ShipmentStatus
from app.rating.pipeline import Parcel
from app.shipping.idempotency import IdempotencyConflict
from app.shipping.service import ShipmentRequest, ShippingService
from mock_services import mock_transport
from mock_services.colissimo import ColissimoMock

pytestmark = pytest.mark.pg

SENDER = Address(
    name="Entrepot Demo",
    company="ENTREPOT DEMO",
    line1="12 rue des Docks",
    postcode="93200",
    city="Saint-Denis",
)
RECIPIENT = Address(
    name="Camille Martin",
    line1="3 cours Napoleon",
    postcode="20000",
    city="Ajaccio",
)
PARCEL = Parcel(Decimal("2.3"), Decimal("30"), Decimal("20"), Decimal("15"))


class FakeAdapter(CarrierAdapter):
    """Scripted adapter; ``create_effects``/``find_effect`` are Label, None or exceptions."""

    code = "fake"

    def __init__(
        self,
        *,
        create_effects: list[object] | None = None,
        find_effect: object = None,
        create_delay: float = 0.0,
    ) -> None:
        self.create_effects = list(create_effects or [])
        self.find_effect = find_effect
        self.create_delay = create_delay
        self.create_calls = 0
        self.find_calls = 0
        self.references: list[str] = []
        self._lock = threading.Lock()

    def create_label(self, request: LabelRequest) -> Label:
        with self._lock:
            self.create_calls += 1
            self.references.append(request.reference)
            call_number = self.create_calls
            effect = self.create_effects.pop(0) if self.create_effects else None
        if self.create_delay:
            time.sleep(self.create_delay)
        if isinstance(effect, Exception):
            raise effect
        if isinstance(effect, Label):
            return effect
        return Label(self.code, request.reference, f"TRACK-{call_number}")

    def find_label(self, reference: str) -> Label | None:
        self.find_calls += 1
        if isinstance(self.find_effect, Exception):
            raise self.find_effect
        return self.find_effect  # type: ignore[return-value]

    def track(self, tracking_number: str) -> list[TrackingEvent]:
        return []

    def find_pickup_points(
        self, postcode: str, country: str = "FR", limit: int = 10
    ) -> list[PickupPoint]:
        return []


def make_request(merchant_id: int, order_ref: str = "A001", **overrides) -> ShipmentRequest:
    values: dict = {
        "merchant_id": merchant_id,
        "merchant_code": "DEMO",
        "order_ref": order_ref,
        "carrier": "fake",
        "service": "fake_home",
        "sender": SENDER,
        "recipient": RECIPIENT,
        "parcel": PARCEL,
        "price_eur": Decimal("12.34"),
    }
    values.update(overrides)
    return ShipmentRequest(**values)


@pytest.fixture
def session_factory(pg_engine):
    factory = sessionmaker(bind=pg_engine, expire_on_commit=False)
    with factory() as session:
        session.execute(text("TRUNCATE shipments, orders, merchants RESTART IDENTITY CASCADE"))
        session.commit()
    yield factory
    with factory() as session:
        session.execute(text("TRUNCATE shipments, orders, merchants RESTART IDENTITY CASCADE"))
        session.commit()


@pytest.fixture
def merchant_id(session_factory):
    with session_factory() as session:
        merchant = Merchant(code="DEMO", name="Demo shop", api_key_hash="x" * 64)
        session.add(merchant)
        session.commit()
        return merchant.id


def test_two_concurrent_requests_create_one_label(session_factory, merchant_id):
    adapter = FakeAdapter(create_delay=0.3)
    service = ShippingService(
        session_factory,
        {"fake": adapter},
        wait_timeout=10.0,
        poll_interval=0.02,
    )
    request = make_request(merchant_id, order_ref="CONCURRENT-1")
    barrier = threading.Barrier(2)
    results: list = []
    errors: list[Exception] = []
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        try:
            outcome = service.create(request)
        except Exception as exc:  # noqa: BLE001 - surfaced by the assertions below
            with lock:
                errors.append(exc)
            return
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert not any(thread.is_alive() for thread in threads)
    assert errors == []
    assert len(results) == 2
    assert adapter.create_calls == 1
    assert len({result.shipment_id for result in results}) == 1
    assert len({result.tracking_number for result in results}) == 1
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Shipment)) == 1


def test_timeout_after_label_created_is_reconciled_without_duplicate(
    session_factory, merchant_id
):
    mock = ColissimoMock("123456", "test-password")
    client = httpx.Client(transport=mock_transport(mock.handle))
    inner = ColissimoAdapter(client, "http://colissimo.mock", "123456", "test-password")
    adapter = GuardedAdapter(
        inner,
        TokenBucket(1000.0, 100, carrier="colissimo"),
        retry=partial(call_with_retry, sleep=lambda _seconds: None),
    )
    service = ShippingService(session_factory, {"colissimo": adapter})
    request = make_request(
        merchant_id,
        order_ref="TIMEOUT-1-SIMTIMEOUT",
        carrier="colissimo",
        service="colissimo_home",
    )

    outcome = service.create(request)

    reference = "OW-DEMO-TIMEOUT-1-SIMTIMEOUT"
    assert outcome.status is ShipmentStatus.CREATED
    assert outcome.tracking_number == mock.labels[reference][0]
    assert len(mock.labels[reference]) == 1
    client.close()


def test_same_business_key_with_different_body_conflicts(session_factory, merchant_id):
    service = ShippingService(session_factory, {"fake": FakeAdapter()})
    first = service.create(make_request(merchant_id, order_ref="CONFLICT-1"))

    changed = make_request(
        merchant_id,
        order_ref="CONFLICT-1",
        service="fake_pickup",
    )

    with pytest.raises(IdempotencyConflict) as exc:
        service.create(changed)
    assert exc.value.shipment_id == first.shipment_id


def test_same_idempotency_key_with_different_body_conflicts(session_factory, merchant_id):
    adapter = FakeAdapter()
    service = ShippingService(session_factory, {"fake": adapter})
    first = service.create(make_request(merchant_id, order_ref="KEY-1", idempotency_key="key-1"))

    changed = make_request(merchant_id, order_ref="KEY-2", idempotency_key="key-1")

    with pytest.raises(IdempotencyConflict) as exc:
        service.create(changed)
    assert exc.value.shipment_id == first.shipment_id
    assert adapter.create_calls == 1


def test_same_idempotency_key_after_a_price_change_replays(session_factory, merchant_id):
    adapter = FakeAdapter()
    service = ShippingService(session_factory, {"fake": adapter})
    first = service.create(
        make_request(
            merchant_id,
            order_ref="REPRICE-1",
            idempotency_key="key-reprice",
            price_eur=Decimal("12.34"),
        )
    )

    replayed = service.create(
        make_request(
            merchant_id,
            order_ref="REPRICE-1",
            idempotency_key="key-reprice",
            price_eur=Decimal("15.67"),
        )
    )

    assert replayed.shipment_id == first.shipment_id
    assert replayed.status is ShipmentStatus.CREATED
    assert replayed.created_now is False
    assert adapter.create_calls == 1
    with session_factory() as session:
        shipment = session.get(Shipment, first.shipment_id)
        assert shipment is not None
        assert shipment.price_eur == Decimal("12.34")


def test_identical_resubmission_returns_the_first_outcome(session_factory, merchant_id):
    adapter = FakeAdapter()
    service = ShippingService(session_factory, {"fake": adapter})
    request = make_request(merchant_id, order_ref="REPEAT-1", idempotency_key="key-repeat")

    first = service.create(request)
    second = service.create(request)

    assert second.shipment_id == first.shipment_id
    assert second.tracking_number == first.tracking_number
    assert second.status is ShipmentStatus.CREATED
    assert second.created_now is False
    assert adapter.create_calls == 1


def test_unknown_without_label_retries_with_the_same_reference(session_factory, merchant_id):
    adapter = FakeAdapter(create_effects=[UnknownOutcomeError("fake", "read timeout")])
    service = ShippingService(session_factory, {"fake": adapter})
    request = make_request(merchant_id, order_ref="UNKNOWN-RETRY-1")

    outcome = service.create(request)

    assert outcome.status is ShipmentStatus.CREATED
    assert adapter.create_calls == 2
    assert adapter.find_calls == 1
    assert adapter.references == [outcome.reference, outcome.reference]


def test_unknown_when_lookup_is_unsupported_needs_a_human(session_factory, merchant_id):
    adapter = FakeAdapter(
        create_effects=[UnknownOutcomeError("fake", "read timeout")],
        find_effect=LookupNotSupportedError("fake", "lookup by reference is not supported"),
    )
    service = ShippingService(session_factory, {"fake": adapter})
    request = make_request(merchant_id, order_ref="UNKNOWN-HUMAN-1")

    outcome = service.create(request)

    assert outcome.status is ShipmentStatus.UNKNOWN
    assert outcome.last_error is not None
    assert "人工" in outcome.last_error
    assert adapter.create_calls == 1


def test_permanent_failure_is_retried_on_resubmission(session_factory, merchant_id):
    adapter = FakeAdapter(create_effects=[PermanentError("fake", "address rejected")])
    service = ShippingService(session_factory, {"fake": adapter})
    request = make_request(merchant_id, order_ref="FAILED-1")

    failed = service.create(request)
    assert failed.status is ShipmentStatus.FAILED
    assert failed.last_error is not None
    assert "address rejected" in failed.last_error

    created = service.create(request)
    assert created.status is ShipmentStatus.CREATED
    assert created.shipment_id == failed.shipment_id
    assert adapter.create_calls == 2
    with session_factory() as session:
        shipment = session.get(Shipment, failed.shipment_id)
        assert shipment is not None
        assert shipment.attempts == 2


def test_repeated_unknown_stops_after_max_attempts(session_factory, merchant_id):
    timeouts = [UnknownOutcomeError("fake", "read timeout") for _ in range(10)]
    adapter = FakeAdapter(create_effects=timeouts)
    service = ShippingService(session_factory, {"fake": adapter})

    outcome = service.create(make_request(merchant_id, order_ref="UNKNOWN-LOOP-1"))

    assert outcome.status is ShipmentStatus.UNKNOWN
    assert adapter.create_calls == 3
    assert "人工" in (outcome.last_error or "")
