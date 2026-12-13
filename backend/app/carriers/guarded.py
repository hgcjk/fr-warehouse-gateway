"""Decorator that adds rate limiting, retry and pickup caching to any adapter.

Business code keeps working with :class:`CarrierAdapter`; the registry wraps each
real adapter, so quotas and transient failures are handled inside the carrier
layer (ADR 0003). ``quote`` is pure local rating and is delegated without limiting.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from datetime import date
from typing import Any, TypeVar

from app.carriers.base import (
    CarrierAdapter,
    Label,
    LabelRequest,
    PickupPoint,
    TrackingEvent,
)
from app.carriers.pickup_cache import PickupCache
from app.carriers.ratelimit import TokenBucket
from app.carriers.retry import call_with_retry
from app.rating.pipeline import Parcel, Quote, Unavailable
from app.rating.tariffs import ServiceTariff
from app.rating.zones import Zone

T = TypeVar("T")

logger = logging.getLogger(__name__)


class GuardedAdapter(CarrierAdapter):
    """Wrap an adapter with a per-carrier limiter, retry and pickup cache."""

    def __init__(
        self,
        inner: CarrierAdapter,
        limiter: TokenBucket,
        *,
        pickup_cache: PickupCache | None = None,
        retry: Callable[[Callable[[], Any]], Any] = call_with_retry,
        limiter_timeout: float = 5.0,
        mode: str = "real",
    ) -> None:
        self.inner = inner
        self._limiter = limiter
        self._pickup_cache = pickup_cache
        self._retry = retry
        self._limiter_timeout = limiter_timeout
        self._mode = mode

    @property
    def code(self) -> str:
        return self.inner.code

    @property
    def label_enabled(self) -> bool:
        return self.inner.label_enabled

    def _call(self, operation: str, fn: Callable[[], T]) -> T:
        """Run one carrier call through the limiter and retry policy.

        The limiter is acquired on every attempt, including every retry, so a burst
        of retries cannot exceed the carrier's quota either. One log line records the
        whole call (including retries) with its outcome and duration.
        """
        started = time.perf_counter()
        attempts = 0
        outcome = "ok"

        def attempt() -> T:
            nonlocal attempts
            attempts += 1
            self._limiter.acquire(self._limiter_timeout)
            return fn()

        try:
            return self._retry(attempt)
        except Exception as exc:
            outcome = exc.__class__.__name__
            raise
        finally:
            logger.info(
                "carrier_call",
                extra={
                    "carrier": self.code,
                    "operation": operation,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 3),
                    "attempts": attempts,
                    "outcome": outcome,
                    "mode": self._mode,
                },
            )

    def quote(
        self, tariffs: Iterable[ServiceTariff], parcel: Parcel, zone: Zone, on: date
    ) -> list[Quote | Unavailable]:
        return self.inner.quote(tariffs, parcel, zone, on)

    def create_label(self, request: LabelRequest) -> Label:
        return self._call("create_label", lambda: self.inner.create_label(request))

    def find_label(self, reference: str) -> Label | None:
        return self._call("find_label", lambda: self.inner.find_label(reference))

    def cancel_label(self, reference: str, tracking_number: str | None) -> None:
        self._call(
            "cancel_label",
            lambda: self.inner.cancel_label(reference, tracking_number),
        )

    def track(self, tracking_number: str) -> list[TrackingEvent]:
        return self._call("track", lambda: self.inner.track(tracking_number))

    def find_pickup_points(
        self, postcode: str, country: str = "FR", limit: int = 10
    ) -> list[PickupPoint]:
        cache = self._pickup_cache
        if cache is not None:
            cached = cache.get(self.code, country, postcode, limit)
            if cached is not None:
                return cached
        points = self._call(
            "pickup_points", lambda: self.inner.find_pickup_points(postcode, country, limit)
        )
        # Do not cache an empty answer: it may be temporary, and a negative cache
        # would hide newly opened pickup points for 24 hours.
        if cache is not None and points:
            cache.set(self.code, country, postcode, limit, points)
        return points
