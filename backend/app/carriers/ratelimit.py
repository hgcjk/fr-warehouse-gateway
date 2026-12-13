"""In-process token-bucket rate limiting for carrier adapters.

The limiter protects the upstream carrier: Mondial Relay shares test credentials and
La Poste tracking has a call quota. Each carrier gets its own bucket (see registry).

This is a process-local limiter: when the backend runs multiple processes, every
process keeps its own bucket and therefore allows its own full rate. That is good
enough for v1, which runs a single process; a shared limiter would need Redis.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from app.carriers.errors import RateLimitedError


class TokenBucket:
    """Thread-safe token bucket with an injectable clock and sleep function.

    ``acquire`` takes one token immediately when one is available. Otherwise it
    sleeps until a token has accumulated. If the required wait is longer than
    ``timeout`` it does not sleep and raises :class:`RateLimitedError` instead.
    """

    def __init__(
        self,
        rate_per_second: float,
        burst: int,
        *,
        carrier: str = "unknown",
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate_per_second <= 0:
            raise ValueError("rate_per_second must be positive")
        if burst < 1:
            raise ValueError("burst must be at least 1")
        self._rate = float(rate_per_second)
        self._burst = float(burst)
        self._carrier = carrier
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._tokens = float(burst)
        self._last = clock()

    def _refill(self, now: float) -> None:
        if now <= self._last:
            return
        elapsed = now - self._last
        self._tokens = min(self._burst, self._tokens + elapsed * self._rate)
        self._last = now

    def acquire(self, timeout: float | None = None) -> None:
        with self._lock:
            self._refill(self._clock())
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return

            wait = (1.0 - self._tokens) / self._rate
            if timeout is not None and wait > timeout:
                raise RateLimitedError(
                    self._carrier,
                    "local rate limit",
                    retry_after=wait,
                )

            # Sleep until one token has accumulated. Honour the sleep duration even
            # when the injected clock does not move, so a fake clock cannot make the
            # bucket hand out more tokens than its rate allows.
            target = self._last + wait
            self._sleep(wait)
            now = max(self._clock(), target)
            self._refill(now)
            if self._tokens >= 1.0:
                self._tokens -= 1.0
            else:
                # Floating-point rounding only; the token was consumed by the wait.
                self._tokens = 0.0
