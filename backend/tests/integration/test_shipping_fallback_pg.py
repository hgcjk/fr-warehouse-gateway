"""Channel fallback in label creation against PostgreSQL (ADR 0003).

The fallback only runs after the adapter's own retries are exhausted, so these
tests use ``pg_engine`` with their own sessionmaker, like the T003 tests.
"""

from __future__ import annotations

import threading
import time
from datetime import date
from decimal import Decimal
from functools import partial

import httpx
import pytest
from sqlalchemy import select, text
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
from app.carriers.errors import PermanentError, RetryableError
from app.carriers.guarded import GuardedAdapter
from app.carriers.mondial_relay import MondialRelayAdapter
from app.carriers.ratelimit import TokenBucket
from app.carriers.retry import call_with_retry
from app.models import Merchant, Shipment, ShipmentStatus
from app.rating.pipeline import Parcel, Quote
from app.shipping.service import ShipmentRequest, ShippingService
from app.shipping.state_machine import InvalidTransition
from mock_services import mock_transport
from mock_services.colissimo import ColissimoMock
from mock_services.mondial_relay import MondialRelayMock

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
QUOTE_DATE = date(2026, 1, 1)


class FakeAdapter(CarrierAdapter):
    """Scripted adapter; ``create_effects`` are Label, None or exceptions."""

    def __init__(
        self,
        code: str = "fake",
        *,
        create_effects: list[object] | None = None,
        create_delay: float = 0.0,
    ) -> None:
        self.code = code
        self.create_effects = list(create_effects or [])
        self.create_delay = create_delay
        self.create_calls = 0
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
        return Label(self.code, request.reference, f"TRACK-{self.code}-{call_number}")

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
        "carrier": "primary",
        "service": "primary_home",
        "sender": SENDER,
        "recipient": RECIPIENT,
        "parcel": PARCEL,
        "price_eur": Decimal("12.00"),
    }
    values.update(overrides)
    return ShipmentRequest(**values)


def quote(
    carrier: str,
    service: str,
    price: str,
    *,
    delivery_mode: str = "home",
    service_name: str | None = None,
) -> Quote:
    return Quote(
        carrier=carrier,
        service=service,
        service_name=service_name or service,
        delivery_mode=delivery_mode,
        price=Decimal(price),
        transit_days=2,
        chargeable_weight_kg=Decimal("2.3"),
        tariff_valid_from=QUOTE_DATE,
        breakdown=(),
    )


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


def test_retryable_primary_switches_to_a_channel_within_the_threshold(
    session_factory, merchant_id
):
    primary = FakeAdapter("primary", create_effects=[RetryableError("primary", "503")])
    backup = FakeAdapter("backup")
    quoter_calls: list[ShipmentRequest] = []

    def quoter(req: ShipmentRequest) -> list[Quote]:
        quoter_calls.append(req)
        return [
            quote("primary", "primary_home", "12.00"),
            quote("backup", "backup_home", "12.40"),
        ]

    service = ShippingService(
        session_factory,
        {"primary": primary, "backup": backup},
        quoter=quoter,
    )

    outcome = service.create(make_request(merchant_id, order_ref="FALLBACK-SWITCH-1"))

    assert outcome.status is ShipmentStatus.CREATED
    assert outcome.carrier == "backup"
    assert outcome.service == "backup_home"
    assert outcome.fallback_reason is not None
    assert "自动改用" in outcome.fallback_reason
    assert outcome.reference.endswith("-F1")
    assert backup.references == [outcome.reference]
    assert primary.create_calls == 1
    assert len(quoter_calls) == 1
    with session_factory() as session:
        shipment = session.get(Shipment, outcome.shipment_id)
        assert shipment is not None
        assert shipment.carrier == "backup"
        assert shipment.price_eur == Decimal("12.40")
        assert shipment.fallback_reason == outcome.fallback_reason
        assert shipment.attempts == 2


def test_over_threshold_returns_alternatives_and_retry_with_creates_the_label(
    session_factory, merchant_id
):
    primary = FakeAdapter("primary", create_effects=[RetryableError("primary", "503")])
    backup = FakeAdapter("backup")

    def quoter(req: ShipmentRequest) -> list[Quote]:
        return [
            quote("primary", "primary_home", "12.00"),
            quote("backup", "backup_home", "14.00"),
        ]

    service = ShippingService(
        session_factory,
        {"primary": primary, "backup": backup},
        quoter=quoter,
    )
    request = make_request(merchant_id, order_ref="FALLBACK-CONFIRM-1")

    confirmed = service.create(request)

    assert confirmed.status is ShipmentStatus.FAILED
    assert confirmed.alternatives
    option = confirmed.alternatives[0]
    assert option.carrier == "backup"
    assert option.extra_eur == Decimal("2.00")
    assert "需确认" in (confirmed.last_error or "")
    assert backup.create_calls == 0

    retried = service.retry_with(confirmed.shipment_id, option.carrier, option.service, request)

    assert retried.status is ShipmentStatus.CREATED
    assert retried.carrier == "backup"
    assert retried.service == "backup_home"
    assert retried.reference.endswith("-F2")
    assert retried.fallback_reason is not None
    assert "用户确认" in retried.fallback_reason
    assert backup.references == [retried.reference]


def test_permanent_failure_does_not_fall_back_and_does_not_quote(session_factory, merchant_id):
    primary = FakeAdapter("primary", create_effects=[PermanentError("primary", "address rejected")])
    backup = FakeAdapter("backup")
    quoter_calls: list[ShipmentRequest] = []

    def quoter(req: ShipmentRequest) -> list[Quote]:
        quoter_calls.append(req)
        return [quote("backup", "backup_home", "12.10")]

    service = ShippingService(
        session_factory,
        {"primary": primary, "backup": backup},
        quoter=quoter,
    )

    outcome = service.create(make_request(merchant_id, order_ref="FALLBACK-PERMANENT-1"))

    assert outcome.status is ShipmentStatus.FAILED
    assert outcome.alternatives == ()
    assert quoter_calls == []
    assert primary.create_calls == 1
    assert backup.create_calls == 0


def test_a_retryable_fallback_channel_fails_without_a_second_fallback(
    session_factory, merchant_id
):
    primary = FakeAdapter("primary", create_effects=[RetryableError("primary", "503")])
    backup = FakeAdapter("backup", create_effects=[RetryableError("backup", "503")])
    quoter_calls: list[ShipmentRequest] = []

    def quoter(req: ShipmentRequest) -> list[Quote]:
        quoter_calls.append(req)
        return [
            quote("primary", "primary_home", "12.00"),
            quote("backup", "backup_home", "12.40"),
        ]

    service = ShippingService(
        session_factory,
        {"primary": primary, "backup": backup},
        quoter=quoter,
    )

    outcome = service.create(make_request(merchant_id, order_ref="FALLBACK-TWICE-1"))

    assert outcome.status is ShipmentStatus.FAILED
    assert outcome.carrier == "backup"
    assert outcome.fallback_reason is not None
    assert primary.create_calls == 1
    assert backup.create_calls == 1
    assert len(quoter_calls) == 1


def test_without_a_quoter_a_retryable_failure_is_failed_as_before(session_factory, merchant_id):
    primary = FakeAdapter("primary", create_effects=[RetryableError("primary", "503")])
    backup = FakeAdapter("backup")
    service = ShippingService(session_factory, {"primary": primary, "backup": backup})

    outcome = service.create(make_request(merchant_id, order_ref="FALLBACK-NO-QUOTER-1"))

    assert outcome.status is ShipmentStatus.FAILED
    assert outcome.carrier == "primary"
    assert outcome.alternatives == ()
    assert primary.create_calls == 1
    assert backup.create_calls == 0


def test_colissimo_500_switches_to_the_mondial_relay_mock(session_factory, merchant_id):
    colissimo_mock = ColissimoMock("123456", "test-password")
    colissimo_client = httpx.Client(transport=mock_transport(colissimo_mock.handle))
    colissimo = GuardedAdapter(
        ColissimoAdapter(
            colissimo_client,
            "http://colissimo.mock",
            "123456",
            "test-password",
        ),
        TokenBucket(1000.0, 100, carrier="colissimo"),
        retry=partial(call_with_retry, sleep=lambda _seconds: None),
    )
    mondial_mock = MondialRelayMock("MOCKMR01", "mock-private-key")
    mondial_client = httpx.Client(transport=mock_transport(mondial_mock.handle))
    mondial = MondialRelayAdapter(
        mondial_client,
        "http://mondial.mock",
        "MOCKMR01",
        "mock-private-key",
    )

    def quoter(req: ShipmentRequest) -> list[Quote]:
        return [
            quote("colissimo", "colissimo_home", "6.00", service_name="Colissimo Domicile"),
            quote(
                "mondial_relay",
                "mondial_relay_home",
                "6.50",
                service_name="Mondial Relay Domicile",
            ),
        ]

    service = ShippingService(
        session_factory,
        {"colissimo": colissimo, "mondial_relay": mondial},
        quoter=quoter,
    )
    request = make_request(
        merchant_id,
        order_ref="SIM-FALLBACK-SIM500",
        carrier="colissimo",
        service="colissimo_home",
        price_eur=Decimal("6.00"),
    )

    try:
        outcome = service.create(request)
    finally:
        colissimo_client.close()
        mondial_client.close()

    assert outcome.status is ShipmentStatus.CREATED
    assert outcome.carrier == "mondial_relay"
    assert outcome.reference.endswith("-F1")
    assert len(mondial_mock.labels[outcome.reference]) == 1
    assert outcome.tracking_number == mondial_mock.labels[outcome.reference][0]
    with session_factory() as session:
        shipment = session.get(Shipment, outcome.shipment_id)
        assert shipment is not None
        assert shipment.status == ShipmentStatus.CREATED.value
        assert shipment.carrier == "mondial_relay"


def test_retry_with_rejects_a_shipment_that_is_not_failed(session_factory, merchant_id):
    adapter = FakeAdapter("primary")
    service = ShippingService(
        session_factory,
        {"primary": adapter},
        quoter=lambda req: [quote("primary", "primary_home", "12.00")],
    )
    request = make_request(merchant_id, order_ref="FALLBACK-STATE-1")
    created = service.create(request)

    with pytest.raises(InvalidTransition):
        service.retry_with(created.shipment_id, "primary", "primary_home", request)


def test_retry_with_rejects_a_channel_missing_from_the_quotes(session_factory, merchant_id):
    primary = FakeAdapter("primary", create_effects=[RetryableError("primary", "503")])
    backup = FakeAdapter("backup")
    quotes = [
        quote("primary", "primary_home", "12.00"),
        quote("backup", "backup_home", "14.00"),
    ]
    service = ShippingService(
        session_factory,
        {"primary": primary, "backup": backup},
        quoter=lambda req: quotes,
    )
    request = make_request(merchant_id, order_ref="FALLBACK-UNKNOWN-CHANNEL-1")
    failed = service.create(request)

    with pytest.raises(ValueError, match="不在当前报价中"):
        service.retry_with(failed.shipment_id, "other", "other_home", request)


def test_retry_with_rejects_a_different_delivery_mode(session_factory, merchant_id):
    primary = FakeAdapter("primary", create_effects=[RetryableError("primary", "503")])
    backup = FakeAdapter("backup")
    calls = 0

    def quoter(req: ShipmentRequest) -> list[Quote]:
        nonlocal calls
        calls += 1
        if calls == 1:
            return [
                quote("primary", "primary_home", "12.00"),
                quote("backup", "backup_home", "14.00"),
            ]
        # The same service code now claims to be a pickup service.
        return [quote("backup", "backup_home", "14.00", delivery_mode="pickup")]

    service = ShippingService(
        session_factory,
        {"primary": primary, "backup": backup},
        quoter=quoter,
    )
    request = make_request(merchant_id, order_ref="FALLBACK-MODE-1")
    failed = service.create(request)
    assert failed.status is ShipmentStatus.FAILED

    with pytest.raises(ValueError, match="派送方式"):
        service.retry_with(failed.shipment_id, "backup", "backup_home", request)


def test_retry_with_rejects_a_missing_quoter(session_factory, merchant_id):
    primary = FakeAdapter("primary", create_effects=[RetryableError("primary", "503")])
    service = ShippingService(session_factory, {"primary": primary})
    request = make_request(merchant_id, order_ref="FALLBACK-NO-QUOTER-RETRY-1")
    failed = service.create(request)

    with pytest.raises(ValueError, match="没有报价器"):
        service.retry_with(failed.shipment_id, "primary", "primary_home", request)


def test_retry_with_uses_f3_after_an_existing_f2_reference(session_factory, merchant_id):
    primary = FakeAdapter("primary", create_effects=[RetryableError("primary", "503")])
    backup = FakeAdapter("backup")
    quotes = [
        quote("primary", "primary_home", "12.00"),
        quote("backup", "backup_home", "14.00"),
    ]
    service = ShippingService(
        session_factory,
        {"primary": primary, "backup": backup},
        quoter=lambda req: quotes,
    )
    request = make_request(merchant_id, order_ref="FALLBACK-F3-1")
    failed = service.create(request)
    assert failed.status is ShipmentStatus.FAILED
    with session_factory() as session:
        shipment = session.get(Shipment, failed.shipment_id)
        assert shipment is not None
        shipment.reference = "OW-DEMO-FALLBACK-F3-1-F2"
        session.commit()

    outcome = service.retry_with(failed.shipment_id, "backup", "backup_home", request)

    assert outcome.status is ShipmentStatus.CREATED
    assert outcome.reference.endswith("-F3")
    with session_factory() as session:
        shipment = session.execute(select(Shipment)).scalar_one()
        assert shipment.status == ShipmentStatus.CREATED.value
