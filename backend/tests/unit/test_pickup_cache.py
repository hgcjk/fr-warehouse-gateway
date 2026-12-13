"""Pickup-cache tests: fake Redis client, fake clock, no real sleeping."""

from __future__ import annotations

import json
from decimal import Decimal

import redis

from app.carriers import pickup_cache
from app.carriers.base import PickupPoint
from app.carriers.pickup_cache import InMemoryPickupCache, RedisPickupCache, cache_key


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.set_calls: list[tuple[str, str, int | None]] = []

    def get(self, key: str) -> str | None:
        return self.data.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.data[key] = value
        self.set_calls.append((key, value, ex))
        return True


POINTS = [
    PickupPoint(
        id="P-001",
        name="Point Relais Bastille",
        address="12 rue de la Roquette",
        postcode="75011",
        city="Paris",
        country="FR",
        latitude=Decimal("48.8534"),
        longitude=Decimal("2.3717"),
        opening_hours={"mon": "09:00-18:00", "sat": "09:00-12:00"},
    )
]


def test_redis_round_trip_keeps_decimals_and_opening_hours():
    client = FakeRedis()
    cache = RedisPickupCache(client)

    cache.set("mondial_relay", "FR", "75011", 10, POINTS)
    result = cache.get("mondial_relay", "FR", "75011", 10)

    assert result == POINTS
    raw = json.loads(client.data[cache_key("mondial_relay", "FR", "75011", 10)])
    assert raw[0]["latitude"] == "48.8534"
    assert raw[0]["longitude"] == "2.3717"
    assert raw[0]["opening_hours"] == {"mon": "09:00-18:00", "sat": "09:00-12:00"}


def test_ttl_is_passed_to_set():
    client = FakeRedis()
    cache = RedisPickupCache(client, ttl_seconds=60)

    cache.set("colissimo", "FR", "20000", 5, POINTS)

    assert client.set_calls[0][2] == 60


def test_cache_key_format_and_miss():
    cache = RedisPickupCache(FakeRedis())

    assert cache.get("mondial_relay", "FR", "75011", 10) is None
    assert cache_key("mondial_relay", "FR", "75011", 10) == "pickup:mondial_relay:FR:75011:10"


def test_redis_failure_degrades_to_miss_and_ignores_set(monkeypatch):
    warnings: list[tuple] = []

    class BrokenRedis:
        def get(self, key: str) -> None:
            raise redis.exceptions.ConnectionError("redis is down")

        def set(self, key: str, value: str, ex: int | None = None) -> None:
            raise redis.exceptions.ConnectionError("redis is down")

    monkeypatch.setattr(
        pickup_cache.logger, "warning", lambda *args, **kwargs: warnings.append(args)
    )
    cache = RedisPickupCache(BrokenRedis())

    assert cache.get("mondial_relay", "FR", "75011", 10) is None
    cache.set("mondial_relay", "FR", "75011", 10, POINTS)

    assert len(warnings) == 2
    assert all("pickup cache" in args[0] for args in warnings)


def test_memory_cache_expires():
    clock = FakeClock()
    cache = InMemoryPickupCache(ttl_seconds=10, clock=clock)

    cache.set("mondial_relay", "FR", "75011", 10, POINTS)
    clock.advance(9)
    assert cache.get("mondial_relay", "FR", "75011", 10) == POINTS

    clock.advance(1)
    assert cache.get("mondial_relay", "FR", "75011", 10) is None
