"""Mondial Relay adapter vs the SOAP mock: HTTP 200 + STAT codes become error classes."""

import hashlib
from xml.etree import ElementTree as ET

import httpx
import pytest

from app.carriers.errors import (
    LookupNotSupportedError,
    PermanentError,
    RateLimitedError,
    RetryableError,
    UnknownOutcomeError,
)
from app.carriers.mondial_relay import (
    CREATION_ETIQUETTE_PARAMS,
    NS,
    MondialRelayAdapter,
    build_creation_params,
    error_for_stat,
    parse_result,
    security_key,
)
from mock_services import mock_transport
from mock_services.mondial_relay import ORDER, MondialRelayMock
from tests.contract.samples import fixture, label_request

BRAND, KEY = "MOCKMR01", "mock-private-key"


@pytest.fixture
def mock():
    return MondialRelayMock(BRAND, KEY)


def adapter_for(mock, key=KEY):
    client = httpx.Client(transport=mock_transport(mock.handle))
    return MondialRelayAdapter(client, "http://mr.mock/Web_Services.asmx", BRAND, key)


def pickup(reference="OW-DEMO-A001"):
    return label_request(reference, service="mondial_relay_pickup", pickup_point_id="020563")


def fixture_params():
    root = ET.parse(fixture("mondial_relay/WSI2_CreationEtiquette_request.xml")).getroot()
    node = root.find(f".//{{{NS}}}WSI2_CreationEtiquette")
    return {c.tag.split("}")[-1]: (c.text or "").strip() for c in node}


def test_adapter_and_mock_agree_on_parameter_order():
    assert CREATION_ETIQUETTE_PARAMS == tuple(ORDER)


def test_request_matches_fixture():
    sample = fixture_params()
    built = build_creation_params(pickup(), BRAND)
    built["Security"] = security_key(built, CREATION_ETIQUETTE_PARAMS, KEY)
    assert built == sample
    assert built["Poids"] == "2300"  # grams
    assert built["ModeLiv"] == "24R"


def test_security_key_is_upper_md5_of_ordered_values():
    key = security_key({"Enseigne": "A", "ModeCol": "B"}, ("ModeCol", "Enseigne"), "K")
    assert key == hashlib.md5(b"BAK").hexdigest().upper()  # values in order, then the key


def test_parse_fixture_responses():
    ok = parse_result(
        fixture("mondial_relay/WSI2_CreationEtiquette_response_ok.xml").read_text("utf-8"),
        "WSI2_CreationEtiquette",
    )
    assert ok["STAT"] == "0" and ok["ExpeditionNum"] == "00000001"
    bad = parse_result(
        fixture("mondial_relay/WSI2_CreationEtiquette_response_stat97.xml").read_text("utf-8"),
        "WSI2_CreationEtiquette",
    )
    assert isinstance(error_for_stat(bad["STAT"]), PermanentError)


@pytest.mark.parametrize(
    ("stat", "expected"),
    [
        ("0", None),
        ("1", PermanentError),
        ("20", PermanentError),
        ("80", PermanentError),
        ("97", PermanentError),
        ("98", RetryableError),
        ("99", RetryableError),
    ],
)
def test_stat_classification(stat, expected):
    error = error_for_stat(stat)
    if expected is None:
        assert error is None
    else:
        assert type(error) is expected
        assert error.code == stat


def test_create_label_pickup(mock):
    label = adapter_for(mock).create_label(pickup())
    assert label.tracking_number == "00000001"
    assert label.label_url.startswith("https://www.mondialrelay.com/ww2/PDF/")
    assert mock.labels == {"OW-DEMO-A001": ["00000001"]}


def test_create_label_home(mock):
    label = adapter_for(mock).create_label(label_request(service="mondial_relay_home"))
    assert label.tracking_number


def test_wrong_private_key_is_http_200_stat_97(mock):
    with pytest.raises(PermanentError) as exc:
        adapter_for(mock, key="wrong").create_label(pickup())
    assert exc.value.code == "97"


def test_stat_99_is_retryable(mock):
    with pytest.raises(RetryableError) as exc:
        adapter_for(mock).create_label(pickup("OW-A002-SIM99"))
    assert exc.value.code == "99"


def test_stat_80_is_permanent(mock):
    with pytest.raises(PermanentError):
        adapter_for(mock).create_label(pickup("OW-A003-SIM80"))


def test_http_500_soap_fault_is_retryable(mock):
    with pytest.raises(RetryableError):
        adapter_for(mock).create_label(pickup("OW-A004-SIM500"))


def test_http_429_is_rate_limited(mock):
    with pytest.raises(RateLimitedError) as exc:
        adapter_for(mock).create_label(pickup("OW-A005-SIM429"))
    assert exc.value.retry_after == 2.0


def test_timeout_is_unknown_and_lookup_is_not_supported(mock):
    adapter = adapter_for(mock)
    with pytest.raises(UnknownOutcomeError):
        adapter.create_label(pickup("OW-A006-SIMTIMEOUT"))
    assert len(mock.labels["OW-A006-SIMTIMEOUT"]) == 1
    with pytest.raises(LookupNotSupportedError):
        adapter.find_label("OW-A006-SIMTIMEOUT")


def test_pickup_without_relay_fails_before_calling(mock):
    with pytest.raises(PermanentError):
        adapter_for(mock).create_label(label_request(service="mondial_relay_pickup"))
    assert mock.calls == 0


def test_garbage_200_body_is_retryable():
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text="not xml"))
    )
    adapter = MondialRelayAdapter(client, "http://mr.mock/", BRAND, KEY)
    with pytest.raises(RetryableError):
        adapter.create_label(pickup())
