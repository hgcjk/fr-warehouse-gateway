"""Pickup-point lookup cache (24 h by default) with Redis and in-memory backends.

Pickup-point searches change rarely (a relay can close, but not within a day) and
carrier quotas are tight, so the adapter layer caches them per carrier, country,
postcode and result limit. Cache failures must never break a search: the Redis
backend logs a warning and behaves as a miss.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any, Protocol

import redis

from app.carriers.base import PickupPoint

logger = logging.getLogger(__name__)


class PickupCache(Protocol):
    def get(
        self, carrier: str, country: str, postcode: str, limit: int
    ) -> list[PickupPoint] | None: ...

    def set(
        self, carrier: str, country: str, postcode: str, limit: int, points: list[PickupPoint]
    ) -> None: ...


def cache_key(carrier: str, country: str, postcode: str, limit: int) -> str:
    return f"pickup:{carrier}:{country}:{postcode}:{limit}"


def _decimal_or_none(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _encode(points: list[PickupPoint]) -> str:
    payload = [
        {
            "id": point.id,
            "name": point.name,
            "address": point.address,
            "postcode": point.postcode,
            "city": point.city,
            "country": point.country,
            "latitude": None if point.latitude is None else str(point.latitude),
            "longitude": None if point.longitude is None else str(point.longitude),
            "opening_hours": dict(point.opening_hours),
        }
        for point in points
    ]
    return json.dumps(payload)


def _decode(raw: str | bytes) -> list[PickupPoint]:
    return [
        PickupPoint(
            id=str(item["id"]),
            name=str(item["name"]),
            address=str(item["address"]),
            postcode=str(item["postcode"]),
            city=str(item["city"]),
            country=str(item.get("country", "FR")),
            latitude=_decimal_or_none(item.get("latitude")),
            longitude=_decimal_or_none(item.get("longitude")),
            opening_hours=dict(item.get("opening_hours") or {}),
        )
        for item in json.loads(raw)
    ]


class RedisPickupCache:
    """Redis-backed cache; only ``get`` and ``set(..., ex=ttl)`` are used."""

    def __init__(self, redis_client: Any, ttl_seconds: int = 86400) -> None:
        self._redis = redis_client
        self._ttl = ttl_seconds

    @classmethod
    def from_url(cls, url: str) -> RedisPickupCache:
        return cls(redis.Redis.from_url(url))

    def get(
        self, carrier: str, country: str, postcode: str, limit: int
    ) -> list[PickupPoint] | None:
        key = cache_key(carrier, country, postcode, limit)
        try:
            raw = self._redis.get(key)
        except Exception as exc:  # noqa: BLE001 - cache degradation must be total
            logger.warning("pickup cache get failed for %s: %s", key, exc)
            return None
        if raw is None:
            return None
        try:
            return _decode(raw)
        except Exception as exc:  # noqa: BLE001 - a broken cache value must not break the search
            logger.warning("pickup cache value for %s is invalid: %s", key, exc)
            return None

    def set(
        self, carrier: str, country: str, postcode: str, limit: int, points: list[PickupPoint]
    ) -> None:
        key = cache_key(carrier, country, postcode, limit)
        try:
            self._redis.set(key, _encode(points), ex=self._ttl)
        except Exception as exc:  # noqa: BLE001 - cache degradation must be total
            logger.warning("pickup cache set failed for %s: %s", key, exc)


class InMemoryPickupCache:
    """Process-local cache for local development and tests."""

    def __init__(
        self, ttl_seconds: int = 86400, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._store: dict[str, tuple[float, list[PickupPoint]]] = {}

    def get(
        self, carrier: str, country: str, postcode: str, limit: int
    ) -> list[PickupPoint] | None:
        key = cache_key(carrier, country, postcode, limit)
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, points = entry
        if self._clock() >= expires_at:
            self._store.pop(key, None)
            return None
        return list(points)

    def set(
        self, carrier: str, country: str, postcode: str, limit: int, points: list[PickupPoint]
    ) -> None:
        key = cache_key(carrier, country, postcode, limit)
        self._store[key] = (self._clock() + self._ttl, list(points))
