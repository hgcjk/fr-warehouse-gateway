"""Colissimo adapter vs the SLS mock and the fixture messages."""

import json
from dataclasses import replace
from decimal import Decimal

import httpx
import pytest

from app.carriers.colissimo import (
    ColissimoAdapter,
    build_generate_label_payload,
    parse_generate_label_response,
)
from app.carriers.errors import (
    PermanentError,
    RateLimitedError,
    RetryableError,
    UnknownOutcomeError,
)
from app.rating.pipeline import Parcel
from mock_services import mock_transport
from mock_services.colissimo import ColissimoMock
from tests.contract.samples import fixture, label_request

CONTRACT, PASSWORD = "123456", "test-password"


@pytest.fixture
def mock():
    return ColissimoMock(CONTRACT, PASSWORD)


def adapter_for(mock, password=PASSWORD):
    client = httpx.Client(transport=mock_transport(mock.handle))
    return ColissimoAdapter(client, "http://colissimo.mock", CONTRACT, password)


def key_paths(obj, prefix=""):
    if isinstance(obj, dict):
        return {p for k, v in obj.items() for p in key_paths(v, f"{prefix}{k}.")} | {prefix}
    return {prefix}


def test_request_matches_fixture_structure():
    sample = json.loads(fixture("colissimo/generateLabel_request.json").read_text("utf-8"))
    built = build_generate_label_payload(label_request(), CONTRACT, PASSWORD)
    assert key_paths(built) == key_paths(sample)
    assert built["letter"]["service"]["orderNumber"] == "OW-DEMO-A001"
    assert built["letter"]["parcel"]["weight"] == "2.30"


def test_weight_rounds_up_to_ten_grams():
    request = replace(label_request(), parcel=Parcel(Decimal("2.301")))
    payload = build_generate_label_payload(request, CONTRACT, PASSWORD)
    assert payload["letter"]["parcel"]["weight"] == "2.31"


def test_parse_fixture_success_response():
    body = json.loads(fixture("colissimo/generateLabel_response_ok.json").read_text("utf-8"))
    label = parse_generate_label_response("OW-DEMO-A001", body)
    assert label.tracking_number == "6A00000000001"
    assert label.label_pdf.startswith(b"%PDF")


def test_parse_fixture_error_response_is_permanent():
    body = json.loads(
        fixture("colissimo/generateLabel_response_400_credentials.json").read_text("utf-8")
    )
    with pytest.raises(PermanentError) as exc:
        parse_generate_label_response("OW-DEMO-A001", body)
    assert exc.value.code == "30001"


def test_create_label_success(mock):
    label = adapter_for(mock).create_label(label_request())
    assert label.carrier == "colissimo"
    assert label.reference == "OW-DEMO-A001"
    assert label.tracking_number.startswith("6A") and len(label.tracking_number) == 13
    assert label.label_pdf.startswith(b"%PDF")
    assert mock.labels == {"OW-DEMO-A001": [label.tracking_number]}


def test_pickup_service_sends_pickup_location(mock):
    label = adapter_for(mock).create_label(
        label_request(service="colissimo_pickup", pickup_point_id="200150")
    )
    assert label.tracking_number


def test_pickup_without_point_fails_before_calling(mock):
    with pytest.raises(PermanentError):
        adapter_for(mock).create_label(label_request(service="colissimo_pickup"))
    assert mock.calls == 0


def test_unknown_service_is_permanent(mock):
    with pytest.raises(PermanentError):
        adapter_for(mock).create_label(label_request(service="mondial_relay_home"))


def test_bad_credentials_is_permanent_with_carrier_code(mock):
    with pytest.raises(PermanentError) as exc:
        adapter_for(mock, password="wrong").create_label(label_request())
    assert exc.value.code == "30001"
    assert not isinstance(exc.value, RetryableError)


def test_500_is_retryable(mock):
    with pytest.raises(RetryableError) as exc:
        adapter_for(mock).create_label(label_request("OW-A002-SIM500"))
    assert not isinstance(exc.value, RateLimitedError)


def test_429_is_rate_limited_with_retry_after(mock):
    with pytest.raises(RateLimitedError) as exc:
        adapter_for(mock).create_label(label_request("OW-A003-SIM429"))
    assert exc.value.retry_after == 2.0


def test_timeout_after_label_created_is_unknown_and_lookup_finds_it(mock):
    adapter = adapter_for(mock)
    with pytest.raises(UnknownOutcomeError):
        adapter.create_label(label_request("OW-A004-SIMTIMEOUT"))
    found = adapter.find_label("OW-A004-SIMTIMEOUT")
    assert found is not None
    assert [found.tracking_number] == mock.labels["OW-A004-SIMTIMEOUT"]


def test_blind_retry_after_timeout_would_duplicate(mock):
    """Why ADR 0002 forbids retrying an unknown outcome: the carrier creates a second label."""
    adapter = adapter_for(mock)
    for _ in range(2):
        with pytest.raises(UnknownOutcomeError):
            adapter.create_label(label_request("OW-A005-SIMTIMEOUT"))
    assert len(mock.labels["OW-A005-SIMTIMEOUT"]) == 2


def test_lookup_of_never_created_label_returns_none(mock):
    assert adapter_for(mock).find_label("OW-NEVER") is None


def test_connection_failure_is_retryable():
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    client = httpx.Client(transport=httpx.MockTransport(refuse))
    adapter = ColissimoAdapter(client, "http://colissimo.mock", CONTRACT, PASSWORD)
    with pytest.raises(RetryableError):
        adapter.create_label(label_request())


def test_read_timeout_on_lookup_is_retryable_not_unknown():
    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    client = httpx.Client(transport=httpx.MockTransport(slow))
    adapter = ColissimoAdapter(client, "http://colissimo.mock", CONTRACT, PASSWORD)
    with pytest.raises(RetryableError):
        adapter.find_label("OW-DEMO-A001")


def test_non_json_error_body_still_classified():
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(503, text="<html>down</html>"))
    )
    adapter = ColissimoAdapter(client, "http://colissimo.mock", CONTRACT, PASSWORD)
    with pytest.raises(RetryableError) as exc:
        adapter.create_label(label_request())
    assert exc.value.code == "503"
