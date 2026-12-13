"""GET /pickup-points against an in-process registry (mock carrier + memory cache)."""

from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_registry
from app.carriers.pickup_cache import InMemoryPickupCache
from app.carriers.registry import build_registry
from app.config import Settings
from app.main import app
from mock_services import mock_transport
from mock_services.mondial_relay import MondialRelayMock

BRAND, KEY = "MOCKMR01", "mock-private-key"
client = TestClient(app)


@pytest.fixture
def mock():
    return MondialRelayMock(BRAND, KEY)


@pytest.fixture
def registry(mock):
    settings = Settings(
        mondial_relay_enseigne=BRAND,
        mondial_relay_private_key=KEY,
        carrier_rate_per_second=1000.0,
        carrier_rate_burst=10,
    )
    http_client = httpx.Client(transport=mock_transport(mock.handle))
    built = build_registry(settings, http_client, pickup_cache=InMemoryPickupCache())
    app.dependency_overrides[get_registry] = lambda: built
    yield built
    app.dependency_overrides.pop(get_registry, None)


def get_points(registry, **params):
    return client.get(
        "/pickup-points",
        params={"carrier": "mondial_relay", "postcode": "20000", **params},
    )


def test_returns_pickup_points_with_all_fields(registry):
    response = get_points(registry, limit=3)

    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body) == 3
    assert set(body[0]) == {
        "id",
        "name",
        "address",
        "postcode",
        "city",
        "country",
        "latitude",
        "longitude",
        "opening_hours",
    }
    first = body[0]
    assert first["id"] == "020001"
    assert first["name"] == "RELAIS TABAC 20000-1"
    assert first["address"] == "1 RUE DU RELAIS"
    assert (first["postcode"], first["city"], first["country"]) == ("20000", "AJACCIO", "FR")
    assert Decimal(str(first["latitude"])) == Decimal("41.9292")
    assert Decimal(str(first["longitude"])) == Decimal("8.7486")
    assert first["opening_hours"]["mon"] == "09:00-12:00, 14:00-19:00"
    assert "sun" not in first["opening_hours"]


def test_second_identical_request_hits_the_cache(registry, mock):
    first = get_points(registry)
    calls = mock.calls

    second = get_points(registry)

    assert second.status_code == 200
    assert second.json() == first.json()
    assert mock.calls == calls


def test_unknown_carrier_is_404(registry):
    response = get_points(registry, carrier="unknown")

    assert response.status_code == 404
    assert response.json()["code"] == "carrier_not_found"


def test_carrier_without_pickup_support_is_400(registry):
    response = get_points(registry, carrier="colissimo")

    assert response.status_code == 400
    assert response.json()["code"] == "pickup_points_not_supported"


def test_carrier_permanent_error_is_422(registry):
    response = get_points(registry, postcode="2000")

    assert response.status_code == 422
    assert response.json()["code"] == "pickup_points_rejected"
