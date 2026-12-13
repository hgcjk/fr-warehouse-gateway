"""La Poste Suivi client against the mock and the fixture samples."""

import httpx
import pytest

from app.carriers.errors import RateLimitedError
from app.carriers.laposte_suivi import LaPosteSuiviClient
from app.tracking.status_map import TrackingStatus
from mock_services import mock_transport
from mock_services.laposte_suivi import LaPosteSuiviMock

API_KEY = "test-okapi-key"


@pytest.fixture
def mock():
    return LaPosteSuiviMock()


@pytest.fixture
def client(mock):
    with httpx.Client(transport=mock_transport(mock.handle)) as http_client:
        yield LaPosteSuiviClient(http_client, "http://laposte.mock", API_KEY)


def test_in_transit_sample(client):
    result = client.track("6A00000000001")

    assert result.found is True
    assert result.is_final is False
    assert result.id_ship == "6A00000000001"
    assert [event.code for event in result.events] == ["DR1", "PC1", "ET1"]
    assert [event.status for event in result.events] == [
        TrackingStatus.LABEL_CREATED,
        TrackingStatus.PICKED_UP,
        TrackingStatus.IN_TRANSIT,
    ]
    assert all(event.occurred_at.tzinfo is not None for event in result.events)
    assert result.events == tuple(
        sorted(result.events, key=lambda event: event.occurred_at)
    )


def test_delivery_failed_sample(client):
    result = client.track("6A00000000002")

    assert result.found is True
    assert result.is_final is False
    assert [event.code for event in result.events] == ["DR1", "PC1", "MD2", "ND1"]
    assert result.events[-1].status is TrackingStatus.DELIVERY_FAILED
    assert "adresse" in result.events[-1].label


def test_delivered_sample_is_final(client):
    result = client.track("6A00000000003")

    assert result.found is True
    assert result.is_final is True
    assert [event.code for event in result.events] == ["DR1", "PC1", "MD2", "DI1"]
    assert result.events[-1].status is TrackingStatus.DELIVERED


def test_unknown_id_ship_is_not_found_without_raising(client):
    result = client.track("6A99999999999")

    assert result.found is False
    assert result.id_ship == "6A99999999999"
    assert result.is_final is False
    assert result.events == ()


def test_429_is_rate_limited_with_retry_after(client):
    with pytest.raises(RateLimitedError) as exc:
        client.track("6A00000000001-SIM429")
    assert exc.value.retry_after == 2.0


def test_request_uses_okapi_header_and_expected_endpoint(client, mock):
    client.track("6A00000000001")

    request = mock.last_request
    assert request is not None
    assert request.method == "GET"
    assert request.url.path == "/suivi/v2/idships/6A00000000001"
    assert request.url.params["lang"] == "fr_FR"
    assert request.headers["X-Okapi-Key"] == API_KEY
    assert request.headers["Accept"] == "application/json"
