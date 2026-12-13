"""GuardedAdapter tests: cache, per-attempt limiter, registry wiring and mock 429."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from functools import partial

import httpx
import pytest

from app.carriers.base import CarrierAdapter, Label, LabelRequest, PickupPoint, TrackingEvent
from app.carriers.chronopost import ChronopostAdapter
from app.carriers.colissimo import ColissimoAdapter
from app.carriers.errors import (
    CarrierDisabledError,
    RateLimitedError,
    RetryableError,
)
from app.carriers.guarded import GuardedAdapter
from app.carriers.ratelimit import TokenBucket
from app.carriers.registry import build_registry
from app.carriers.retry import call_with_retry
from app.config import Settings
from app.rating.pipeline import Parcel, Quote, Unavailable
from app.rating.tariffs import ServiceTariff
from app.rating.zones import Zone
from mock_services import mock_transport
from mock_services.colissimo import ColissimoMock
from tests.contract.samples import label_request

POINT = PickupPoint(
    id="P-001",
    name="Point Relais",
    address="1 rue du Test",
    postcode="75011",
    city="Paris",
    latitude=Decimal("48.8534"),
    longitude=Decimal("2.3717"),
    opening_hours={"mon": "09:00-18:00"},
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeLimiter:
    def __init__(self) -> None:
        self.acquires = 0

    def acquire(self, timeout: float | None = None) -> None:
        self.acquires += 1


class FakeInner(CarrierAdapter):
    code = "fake"

    def __init__(
        self,
        points: list[PickupPoint] | None = None,
        label_errors: list[Exception] | None = None,
    ) -> None:
        self.points = [] if points is None else points
        self.label_errors = [] if label_errors is None else list(label_errors)
        self.calls = {"create_label": 0, "find_label": 0, "track": 0, "pickup": 0}
        self.quote_calls = 0

    def quote(
        self, tariffs: list[ServiceTariff], parcel: Parcel, zone: Zone, on: date
    ) -> list[Quote | Unavailable]:
        self.quote_calls += 1
        return []

    def create_label(self, request: LabelRequest) -> Label:
        self.calls["create_label"] += 1
        if self.label_errors:
            raise self.label_errors.pop(0)
        return Label(self.code, request.reference, "TRACK-1")

    def find_label(self, reference: str) -> Label | None:
        self.calls["find_label"] += 1
        return None

    def track(self, tracking_number: str) -> list[TrackingEvent]:
        self.calls["track"] += 1
        return []

    def find_pickup_points(
        self, postcode: str, country: str = "FR", limit: int = 10
    ) -> list[PickupPoint]:
        self.calls["pickup"] += 1
        return list(self.points)


def test_cache_hit_skips_inner_and_limiter():
    inner = FakeInner(points=[POINT])
    limiter = FakeLimiter()
    cache = InMemoryCache()
    cache.set(inner.code, "FR", "75011", 10, [POINT])
    adapter = GuardedAdapter(inner, limiter, pickup_cache=cache)

    assert adapter.find_pickup_points("75011") == [POINT]
    assert inner.calls["pickup"] == 0
    assert limiter.acquires == 0


def test_cache_miss_calls_inner_then_stores():
    inner = FakeInner(points=[POINT])
    limiter = FakeLimiter()
    cache = InMemoryCache()
    adapter = GuardedAdapter(inner, limiter, pickup_cache=cache)

    assert adapter.find_pickup_points("75011") == [POINT]
    assert inner.calls["pickup"] == 1
    assert limiter.acquires == 1
    assert cache.get("fake", "FR", "75011", 10) == [POINT]


def test_empty_result_is_not_cached():
    inner = FakeInner(points=[])
    cache = InMemoryCache()
    adapter = GuardedAdapter(inner, FakeLimiter(), pickup_cache=cache)

    assert adapter.find_pickup_points("75011") == []
    assert adapter.find_pickup_points("75011") == []

    assert inner.calls["pickup"] == 2
    assert cache.get("fake", "FR", "75011", 10) is None


def test_limiter_is_acquired_before_every_retry():
    clock = FakeClock()
    inner = FakeInner(label_errors=[RetryableError("fake", "temporary")])
    limiter = FakeLimiter()
    retry = partial(call_with_retry, clock=clock, sleep=clock.sleep, rng=lambda: 0.0)
    adapter = GuardedAdapter(inner, limiter, retry=retry)

    label = adapter.create_label(label_request())

    assert label.tracking_number == "TRACK-1"
    assert inner.calls["create_label"] == 2
    assert limiter.acquires == 2
    assert clock.sleeps == [pytest.approx(1.0)]


def test_disabled_carrier_is_not_retried():
    inner = ChronopostAdapter()
    limiter = FakeLimiter()
    adapter = GuardedAdapter(inner, limiter)

    with pytest.raises(CarrierDisabledError):
        adapter.create_label(label_request())

    assert limiter.acquires == 1


def test_quote_is_delegated_without_limiter():
    inner = FakeInner()
    limiter = FakeLimiter()
    adapter = GuardedAdapter(inner, limiter)

    assert adapter.quote([], Parcel(Decimal("1")), Zone.MAINLAND, date(2026, 12, 14)) == []
    assert inner.quote_calls == 1
    assert limiter.acquires == 0


def test_build_registry_wraps_every_adapter_and_keeps_codes():
    registry = build_registry(Settings(), httpx.Client())

    assert set(registry) == {"colissimo", "mondial_relay", "chronopost", "dpd", "gls"}
    assert all(isinstance(adapter, GuardedAdapter) for adapter in registry.values())
    for code, adapter in registry.items():
        assert adapter.code == code
    assert registry["chronopost"].label_enabled is False


def test_colissimo_429_waits_retry_after_then_retries():
    mock = ColissimoMock("123456", "test-password")
    client = httpx.Client(transport=mock_transport(mock.handle))
    inner = ColissimoAdapter(client, "http://colissimo.mock", "123456", "test-password")
    clock = FakeClock()
    retry = partial(call_with_retry, clock=clock, sleep=clock.sleep, rng=lambda: 0.0)
    limiter = TokenBucket(1000.0, 10, carrier="colissimo")
    adapter = GuardedAdapter(inner, limiter, retry=retry)

    with pytest.raises(RateLimitedError) as exc:
        adapter.create_label(label_request("OW-A003-SIM429"))

    assert exc.value.retry_after == 2.0
    assert mock.calls == 3  # first call + two retries
    assert clock.sleeps == [pytest.approx(2.0), pytest.approx(2.0)]


class InMemoryCache:
    """Tiny fake cache; production code uses app.carriers.pickup_cache.InMemoryPickupCache."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str, str, int], list[PickupPoint]] = {}

    def get(
        self, carrier: str, country: str, postcode: str, limit: int
    ) -> list[PickupPoint] | None:
        return self.store.get((carrier, country, postcode, limit))

    def set(
        self, carrier: str, country: str, postcode: str, limit: int, points: list[PickupPoint]
    ) -> None:
        self.store[(carrier, country, postcode, limit)] = list(points)
