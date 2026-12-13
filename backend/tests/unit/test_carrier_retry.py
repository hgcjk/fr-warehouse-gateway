"""Retry-policy tests: fake clock/sleep, no network."""

from __future__ import annotations

import pytest

from app.carriers.errors import (
    CarrierDisabledError,
    PermanentError,
    RateLimitedError,
    RetryableError,
    UnknownOutcomeError,
)
from app.carriers.retry import call_with_retry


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


def test_retryable_then_success_uses_jittered_backoff():
    clock = FakeClock()
    calls: list[int] = []

    def fn() -> str:
        calls.append(1)
        if len(calls) < 2:
            raise RetryableError("colissimo", "temporary")
        return "ok"

    result = call_with_retry(fn, clock=clock, sleep=clock.sleep, rng=lambda: 0.5)

    assert result == "ok"
    assert len(calls) == 2
    assert clock.sleeps == [pytest.approx(1.1)]  # 1 s + 0.5 * 20%


def test_retries_twice_then_raises_last_error():
    clock = FakeClock()
    errors = [
        RetryableError("colissimo", "first"),
        RetryableError("colissimo", "second"),
        RetryableError("colissimo", "third"),
    ]
    remaining = iter(errors)

    def fn() -> None:
        raise next(remaining)

    with pytest.raises(RetryableError) as exc:
        call_with_retry(fn, clock=clock, sleep=clock.sleep, rng=lambda: 0.5)

    assert exc.value is errors[-1]
    assert clock.sleeps == [pytest.approx(1.1), pytest.approx(2.2)]


def test_rate_limit_waits_retry_after_without_jitter():
    clock = FakeClock()
    calls: list[int] = []

    def fn() -> str:
        calls.append(1)
        if len(calls) == 1:
            raise RateLimitedError("mondial_relay", "429", retry_after=2.0)
        return "ok"

    result = call_with_retry(fn, clock=clock, sleep=clock.sleep, rng=lambda: 1.0)

    assert result == "ok"
    assert clock.sleeps == [pytest.approx(2.0)]


def test_rate_limit_without_retry_after_uses_normal_backoff():
    clock = FakeClock()

    def fn() -> str:
        raise RateLimitedError("mondial_relay", "429")

    with pytest.raises(RateLimitedError):
        call_with_retry(
            fn, max_retries=1, clock=clock, sleep=clock.sleep, rng=lambda: 0.0
        )

    assert clock.sleeps == [pytest.approx(1.0)]


@pytest.mark.parametrize(
    "error",
    [
        PermanentError("colissimo", "bad request"),
        UnknownOutcomeError("colissimo", "read timeout"),
        CarrierDisabledError("chronopost"),
    ],
)
def test_non_retryable_errors_are_raised_once(error):
    clock = FakeClock()
    calls: list[int] = []

    def fn() -> None:
        calls.append(1)
        raise error

    with pytest.raises(type(error)) as exc:
        call_with_retry(fn, clock=clock, sleep=clock.sleep)

    assert exc.value is error
    assert len(calls) == 1
    assert clock.sleeps == []


def test_wait_that_would_exceed_deadline_is_skipped():
    clock = FakeClock()
    error = RetryableError("colissimo", "temporary")

    def fn() -> None:
        clock.advance(1.5)  # the first call itself already used 1.5 s
        raise error

    with pytest.raises(RetryableError) as exc:
        call_with_retry(fn, clock=clock, sleep=clock.sleep, deadline=2.0, rng=lambda: 0.0)

    assert exc.value is error
    assert clock.sleeps == []


def test_retry_after_beyond_deadline_is_not_waited():
    clock = FakeClock()
    error = RateLimitedError("mondial_relay", "429", retry_after=5.0)

    def fn() -> None:
        raise error

    with pytest.raises(RateLimitedError) as exc:
        call_with_retry(fn, clock=clock, sleep=clock.sleep, deadline=3.0)

    assert exc.value is error
    assert clock.sleeps == []
