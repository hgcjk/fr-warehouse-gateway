"""Token-bucket tests: no network and no real sleeping."""

from __future__ import annotations

import threading

import pytest

from app.carriers.errors import RateLimitedError
from app.carriers.ratelimit import TokenBucket


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_burst_capacity_does_not_wait():
    clock = FakeClock()
    bucket = TokenBucket(1.0, 3, carrier="colissimo", clock=clock, sleep=clock.sleep)

    for _ in range(3):
        bucket.acquire()

    assert clock.sleeps == []


def test_waits_until_a_token_has_accumulated():
    clock = FakeClock()
    bucket = TokenBucket(2.0, 1, carrier="colissimo", clock=clock, sleep=clock.sleep)

    bucket.acquire()
    bucket.acquire()
    assert clock.sleeps == [pytest.approx(0.5)]

    bucket.acquire()
    assert clock.sleeps == [pytest.approx(0.5), pytest.approx(0.5)]
    assert clock.now == pytest.approx(1.0)


def test_timeout_raises_without_sleeping():
    clock = FakeClock()
    bucket = TokenBucket(2.0, 1, carrier="mondial_relay", clock=clock, sleep=clock.sleep)
    bucket.acquire()

    with pytest.raises(RateLimitedError) as exc:
        bucket.acquire(timeout=0.25)

    assert exc.value.carrier == "mondial_relay"
    assert exc.value.retry_after == pytest.approx(0.5)
    assert clock.sleeps == []


def test_timeout_is_not_used_when_a_token_is_available():
    clock = FakeClock()
    bucket = TokenBucket(1.0, 1, clock=clock, sleep=clock.sleep)

    bucket.acquire(timeout=0.0)
    assert clock.sleeps == []


def test_concurrent_acquires_never_exceed_burst():
    clock = FakeClock()
    bucket = TokenBucket(100.0, 5, clock=clock, sleep=clock.sleep)
    barrier = threading.Barrier(20)
    granted: list[int] = []
    denied: list[int] = []
    result_lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        try:
            bucket.acquire(timeout=0.0)
        except RateLimitedError:
            with result_lock:
                denied.append(1)
        else:
            with result_lock:
                granted.append(1)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert len(granted) == 5
    assert len(denied) == 15
    assert clock.sleeps == []
