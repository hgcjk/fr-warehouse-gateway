"""Retry policy shared by all carrier adapters (ADR 0003).

Connection timeout 3 s, read timeout 10 s, at most 2 retries, back-off 1 s and
2 s with 0-20% jitter, and a 15 s deadline for one create-label operation. Every
retry carries the same shipment reference (ADR 0002).

Only :class:`RetryableError` (and its :class:`RateLimitedError` subclass) is
retried. Permanent errors and unknown outcomes are raised unchanged: a read
timeout after sending create-label may mean the label already exists, so it must
be looked up instead of retried blindly.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable, Sequence
from typing import TypeVar

from app.carriers.errors import (
    PermanentError,
    RateLimitedError,
    RetryableError,
    UnknownOutcomeError,
)

T = TypeVar("T")

DEFAULT_DELAYS = (1.0, 2.0)


def call_with_retry(
    fn: Callable[[], T],
    *,
    max_retries: int = 2,
    delays: Sequence[float] = DEFAULT_DELAYS,
    jitter: float = 0.2,
    deadline: float = 15.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    rng: Callable[[], float] = random.random,
) -> T:
    """Call ``fn`` and retry transient carrier failures.

    ``RetryableError`` waits according to ``delays`` plus up to ``jitter`` (0-20%);
    ``RateLimitedError`` with a ``retry_after`` waits exactly that long, without
    jitter. When the next wait would cross ``deadline`` (measured from the first
    call) the last error is raised without sleeping. Once retries are exhausted
    the original last exception object is raised.
    """
    start = clock()
    waited = 0.0
    attempt = 0

    while True:
        try:
            return fn()
        except (PermanentError, UnknownOutcomeError):
            raise
        except RateLimitedError as exc:
            last: RetryableError = exc
        except RetryableError as exc:
            last = exc

        if attempt >= max_retries:
            raise last

        if isinstance(last, RateLimitedError) and last.retry_after is not None:
            wait = max(0.0, last.retry_after)
        else:
            delay = delays[min(attempt, len(delays) - 1)] if delays else 0.0
            wait = max(0.0, delay) * (1.0 + jitter * rng())

        # ``waited`` keeps the deadline honest with injected clocks that do not
        # advance while sleeping; the real clock covers time spent inside ``fn``.
        elapsed = max(clock() - start, waited)
        if elapsed + wait > deadline:
            raise last

        sleep(wait)
        waited = elapsed + wait
        attempt += 1
