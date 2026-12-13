"""Mondial Relay WSI4_PointRelais_Recherche: request, parsing, STAT and mock tests."""

import hashlib
from decimal import Decimal
from xml.etree import ElementTree as ET

import httpx
import pytest

from app.carriers.errors import PermanentError
from app.carriers.mondial_relay import (
    NS,
    RECHERCHE_PARAMS,
    MondialRelayAdapter,
    build_recherche_params,
    parse_points,
    parse_result_element,
    security_key,
)
from mock_services import mock_transport
from mock_services.mondial_relay import RECHERCHE_ORDER, MondialRelayMock
from tests.contract.samples import fixture

BRAND, KEY = "MOCKMR01", "mock-private-key"


@pytest.fixture
def mock():
    return MondialRelayMock(BRAND, KEY)


def adapter_for(mock, key=KEY):
    client = httpx.Client(transport=mock_transport(mock.handle))
    return MondialRelayAdapter(client, "http://mr.mock/Web_Services.asmx", BRAND, key)


def fixture_params():
    root = ET.parse(fixture("mondial_relay/WSI4_PointRelais_Recherche_request.xml")).getroot()
    node = root.find(f".//{{{NS}}}WSI4_PointRelais_Recherche")
    return {child.tag.split("}")[-1]: (child.text or "").strip() for child in node}


def test_adapter_and_mock_agree_on_parameter_order():
    assert RECHERCHE_PARAMS == tuple(RECHERCHE_ORDER)


def test_request_matches_fixture_and_security_key_order():
    sample = fixture_params()
    built = build_recherche_params("20000", "FR", 3, BRAND)
    built["Security"] = security_key(built, RECHERCHE_PARAMS, KEY)

    assert built == sample
    assert list(built) == [*RECHERCHE_PARAMS, "Security"]
    assert built["Pays"] == "FR"
    assert built["CP"] == "20000"
    assert built["NombreResultats"] == "3"
    assert built["Ville"] == ""


def test_security_key_is_upper_md5_of_ordered_values_then_private_key():
    key = security_key(
        {"Enseigne": "E", "Pays": "FR", "CP": "20000", "NombreResultats": "3"},
        RECHERCHE_PARAMS,
        "K",
    )
    assert key == hashlib.md5(b"EFR200003K").hexdigest().upper()


def test_parse_ok_fixture():
    text = fixture("mondial_relay/WSI4_PointRelais_Recherche_response_ok.xml").read_text("utf-8")
    result = parse_result_element(text, "WSI4_PointRelais_Recherche")
    points = parse_points(result)

    assert [point.id for point in points] == ["020001", "020002"]
    first = points[0]
    assert first.name == "RELAIS TABAC 20000-1"
    assert first.address == "1 RUE DU RELAIS"
    assert (first.postcode, first.city, first.country) == ("20000", "AJACCIO", "FR")
    assert first.latitude == Decimal("41.9192")
    assert first.longitude == Decimal("8.7386")
    assert first.opening_hours["mon"] == "09:00-12:00, 14:00-19:00"
    assert first.opening_hours["sat"] == "09:00-12:00"
    assert "sun" not in first.opening_hours

    second = points[1]
    assert second.latitude == Decimal("41.9292")
    assert second.opening_hours["mon"] == "09:00-12:00"
    assert second.opening_hours["wed"] == "10:00-13:00"
    assert "tue" not in second.opening_hours  # 0000/0000 means closed


def test_stat95_fixture_is_permanent_error():
    body = fixture("mondial_relay/WSI4_PointRelais_Recherche_response_stat95.xml").read_text(
        "utf-8"
    )
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=body))
    adapter = MondialRelayAdapter(httpx.Client(transport=transport), "http://mr.mock/", BRAND, KEY)

    with pytest.raises(PermanentError) as exc:
        adapter.find_pickup_points("20000")

    assert exc.value.code == "95"


def test_mock_returns_requested_number_of_points(mock):
    points = adapter_for(mock).find_pickup_points("20000", limit=3)

    assert len(points) == 3
    assert [point.name for point in points] == [
        "RELAIS TABAC 20000-1",
        "RELAIS TABAC 20000-2",
        "RELAIS TABAC 20000-3",
    ]
    assert all(len(point.id) == 6 and point.id.isdigit() for point in points)
    assert points[0].latitude == Decimal("41.9292")
    assert points[0].opening_hours["mon"] == "09:00-12:00, 14:00-19:00"
    assert "sun" not in points[0].opening_hours


def test_mock_returns_no_point_for_a_00_postcode(mock):
    assert adapter_for(mock).find_pickup_points("00123") == []


def test_mock_rejects_a_bad_postcode(mock):
    with pytest.raises(PermanentError) as exc:
        adapter_for(mock).find_pickup_points("2000")
    assert exc.value.code == "30"


def test_wrong_private_key_is_http_200_stat_97(mock):
    with pytest.raises(PermanentError) as exc:
        adapter_for(mock, key="wrong").find_pickup_points("20000")
    assert exc.value.code == "97"
