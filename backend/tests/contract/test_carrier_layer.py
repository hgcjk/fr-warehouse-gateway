"""Interface-level checks: error hierarchy, HTTP classification, stubs, registry."""

from datetime import date
from decimal import Decimal as D

import httpx
import pytest

from app.carriers.base import CarrierAdapter, classify_http_status
from app.carriers.chronopost import ChronopostAdapter
from app.carriers.dpd import DpdAdapter
from app.carriers.errors import (
    CarrierDisabledError,
    LookupNotSupportedError,
    PermanentError,
    RateLimitedError,
    RetryableError,
    UnknownOutcomeError,
)
from app.carriers.gls import GlsAdapter
from app.carriers.registry import build_registry
from app.config import Settings
from app.rating.pipeline import Parcel, Quote
from app.rating.service import get_tariffs
from app.rating.zones import Zone
from tests.contract.samples import label_request


@pytest.mark.parametrize(
    ("status", "headers", "cls", "retry_after"),
    [
        (400, {}, PermanentError, None),
        (401, {}, PermanentError, None),
        (404, {}, PermanentError, None),
        (422, {}, PermanentError, None),
        (429, {"Retry-After": "5"}, RateLimitedError, 5.0),
        (429, {}, RateLimitedError, None),
        (429, {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, RateLimitedError, None),
        (500, {}, RetryableError, None),
        (502, {}, RetryableError, None),
        (503, {}, RetryableError, None),
    ],
)
def test_classify_http_status(status, headers, cls, retry_after):
    error = classify_http_status("x", httpx.Response(status, headers=headers), "msg")
    assert type(error) is cls
    if cls is RateLimitedError:
        assert error.retry_after == retry_after


def test_error_hierarchy():
    assert issubclass(RateLimitedError, RetryableError)
    assert issubclass(CarrierDisabledError, PermanentError)
    assert issubclass(LookupNotSupportedError, PermanentError)
    assert not issubclass(UnknownOutcomeError, RetryableError)  # never retried blindly


@pytest.mark.parametrize("cls", [ChronopostAdapter, DpdAdapter, GlsAdapter])
def test_stubs_say_not_enabled(cls):
    stub = cls()
    assert isinstance(stub, CarrierAdapter)
    assert stub.label_enabled is False
    for call in (
        lambda: stub.create_label(label_request()),
        lambda: stub.find_label("X"),
        lambda: stub.track("X"),
        lambda: stub.find_pickup_points("75001"),
    ):
        with pytest.raises(CarrierDisabledError) as exc:
            call()
        assert exc.value.carrier == stub.code


def test_registry_has_every_carrier():
    registry = build_registry(Settings(), httpx.Client())
    assert set(registry) == {"colissimo", "mondial_relay", "chronopost", "dpd", "gls"}
    assert {c for c, a in registry.items() if a.label_enabled} == {"colissimo", "mondial_relay"}


def test_adapter_quote_uses_only_its_own_tariffs():
    registry = build_registry(Settings(), httpx.Client())
    quotes = registry["colissimo"].quote(
        get_tariffs(), Parcel(D("2.3")), Zone.CORSICA, date(2026, 12, 13)
    )
    assert {q.service for q in quotes} == {"colissimo_home", "colissimo_pickup"}
    assert all(isinstance(q, Quote) for q in quotes)
    assert registry["gls"].quote(get_tariffs(), Parcel(D("1")), Zone.MAINLAND, date.today()) == []
