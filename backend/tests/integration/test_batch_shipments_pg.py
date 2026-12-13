"""Batch shipment creation against PostgreSQL (T020).

Carrier calls go through the Colissimo / Mondial Relay MockTransport adapters so
the test exercises the real adapters and the real fallback path, as the
single-shipment API tests do.
"""

from __future__ import annotations

from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_registry, get_shipping_service
from app.carriers.colissimo import ColissimoAdapter
from app.carriers.fallback import FallbackPolicy
from app.carriers.mondial_relay import MondialRelayAdapter
from app.config import settings
from app.db.session import get_session
from app.main import app
from app.models import Merchant, Order
from app.shipping.quoting import quote_for_request
from app.shipping.service import ShippingService
from mock_services import mock_transport
from mock_services.colissimo import ColissimoMock
from mock_services.mondial_relay import MondialRelayMock

pytestmark = pytest.mark.pg

MERCHANT_CODE = "DEMO"
SUMMARY_FIELDS = (
    "created",
    "existing",
    "pending",
    "needs_confirmation",
    "failed",
    "error",
)


def add_order(session_factory, merchant_id: int, order_ref: str, **overrides: object) -> int:
    values: dict[str, object] = {
        "order_ref": order_ref,
        "recipient_name": "Camille Martin",
        "address_line": "14 rue de la Roquette",
        "city": "Paris",
        "postcode": "75011",
        "country": "FR",
        "weight_kg": Decimal("2.300"),
        "length_cm": Decimal("30.0"),
        "width_cm": Decimal("20.0"),
        "height_cm": Decimal("15.0"),
    }
    values.update(overrides)
    with session_factory() as session:
        order = Order(merchant_id=merchant_id, **values)
        session.add(order)
        session.commit()
        return order.id


def add_merchant(session_factory, code: str) -> int:
    with session_factory() as session:
        merchant = Merchant(code=code, name=f"商户 {code}", api_key_hash="x" * 64)
        session.add(merchant)
        session.commit()
        return merchant.id


def batch_payload(
    order_refs: list[str],
    *,
    mode: str = "fixed",
    carrier: str = "colissimo",
    service: str = "colissimo_home",
    **overrides: object,
) -> dict[str, object]:
    values: dict[str, object] = {
        "merchant_code": MERCHANT_CODE,
        "order_refs": order_refs,
        "mode": mode,
    }
    if mode == "fixed":
        values["carrier"] = carrier
        values["service"] = service
    values.update(overrides)
    return values


def empty_summary(**counts: int) -> dict[str, int]:
    summary = dict.fromkeys(SUMMARY_FIELDS, 0)
    summary.update(counts)
    return summary


@pytest.fixture
def session_factory(pg_engine):
    return sessionmaker(bind=pg_engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
def clean_db(pg_engine):
    def truncate() -> None:
        with pg_engine.begin() as connection:
            connection.execute(
                text("TRUNCATE shipments, orders, merchants RESTART IDENTITY CASCADE")
            )

    truncate()
    yield
    truncate()


@pytest.fixture
def merchant_id(clean_db, session_factory) -> int:
    return add_merchant(session_factory, MERCHANT_CODE)


@pytest.fixture
def mock_adapters():
    colissimo_mock = ColissimoMock("123456", "test-password")
    mondial_mock = MondialRelayMock("MOCKMR01", "mock-private-key")
    with (
        httpx.Client(transport=mock_transport(colissimo_mock.handle)) as colissimo_client,
        httpx.Client(transport=mock_transport(mondial_mock.handle)) as mondial_client,
    ):
        adapters = {
            "colissimo": ColissimoAdapter(
                colissimo_client,
                "http://colissimo.mock",
                "123456",
                "test-password",
            ),
            "mondial_relay": MondialRelayAdapter(
                mondial_client,
                "http://mondial.mock",
                "MOCKMR01",
                "mock-private-key",
            ),
        }
        yield adapters, colissimo_mock, mondial_mock


@pytest.fixture
def client(session_factory, mock_adapters):
    adapters, _, _ = mock_adapters
    service = ShippingService(
        session_factory,
        adapters,
        wait_timeout=1.0,
        poll_interval=0.01,
        quoter=quote_for_request,
        fallback_policy=FallbackPolicy(),
    )

    def override_get_session():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_shipping_service] = lambda: service
    app.dependency_overrides[get_registry] = lambda: adapters
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_shipping_service, None)
        app.dependency_overrides.pop(get_registry, None)


def test_fixed_mode_creates_every_order(
    client, session_factory, merchant_id, mock_adapters
) -> None:
    _, colissimo_mock, _ = mock_adapters
    order_refs = ["BATCH-FIXED-1", "BATCH-FIXED-2", "BATCH-FIXED-3"]
    for order_ref in order_refs:
        add_order(session_factory, merchant_id, order_ref)

    response = client.post("/shipments/batch", json=batch_payload(order_refs))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"] == empty_summary(created=3)
    assert [item["order_ref"] for item in body["items"]] == order_refs
    assert [item["outcome"] for item in body["items"]] == ["created"] * 3
    for item in body["items"]:
        assert item["shipment_id"] is not None
        assert item["tracking_number"]
        assert item["carrier"] == "colissimo"
        assert item["service"] == "colissimo_home"
        assert Decimal(item["price_eur"]) > 0
        assert item["message"] is None
    for order_ref in order_refs:
        assert len(colissimo_mock.labels[f"OW-DEMO-{order_ref}"]) == 1


def test_replaying_the_same_batch_returns_existing_without_carrier_calls(
    client, session_factory, merchant_id, mock_adapters
) -> None:
    _, colissimo_mock, _ = mock_adapters
    order_refs = ["BATCH-REPLAY-1", "BATCH-REPLAY-2"]
    for order_ref in order_refs:
        add_order(session_factory, merchant_id, order_ref)
    payload = batch_payload(order_refs)

    first = client.post("/shipments/batch", json=payload)
    assert first.status_code == 200, first.text
    assert first.json()["summary"] == empty_summary(created=2)
    calls_after_first = colissimo_mock.calls

    second = client.post("/shipments/batch", json=payload)

    assert second.status_code == 200, second.text
    body = second.json()
    assert body["summary"] == empty_summary(existing=2)
    assert [item["outcome"] for item in body["items"]] == ["existing", "existing"]
    assert [item["shipment_id"] for item in body["items"]] == [
        item["shipment_id"] for item in first.json()["items"]
    ]
    assert colissimo_mock.calls == calls_after_first


def test_cheapest_mode_picks_the_lowest_home_quote(
    client, session_factory, merchant_id, mock_adapters
) -> None:
    adapters, colissimo_mock, mondial_mock = mock_adapters
    assert "mondial_relay" in adapters
    add_order(session_factory, merchant_id, "BATCH-CHEAPEST-1")

    response = client.post(
        "/shipments/batch",
        json=batch_payload(["BATCH-CHEAPEST-1"], mode="cheapest"),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    item = body["items"][0]
    assert item["outcome"] == "created"
    assert item["carrier"] == "mondial_relay"
    assert item["service"] == "mondial_relay_home"
    assert Decimal(item["price_eur"]) == Decimal("9.42")
    assert body["summary"] == empty_summary(created=1)
    assert len(mondial_mock.labels["OW-DEMO-BATCH-CHEAPEST-1"]) == 1
    assert colissimo_mock.labels == {}


def test_a_missing_order_is_an_error_and_does_not_stop_the_batch(
    client, session_factory, merchant_id, mock_adapters
) -> None:
    _, colissimo_mock, _ = mock_adapters
    add_order(session_factory, merchant_id, "BATCH-OK-1")
    add_order(session_factory, merchant_id, "BATCH-OK-2")

    response = client.post(
        "/shipments/batch",
        json=batch_payload(["BATCH-OK-1", "NO-SUCH-ORDER", "BATCH-OK-2"]),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"] == empty_summary(created=2, error=1)
    outcomes = [item["outcome"] for item in body["items"]]
    assert outcomes == ["created", "error", "created"]
    error_item = body["items"][1]
    assert error_item["order_ref"] == "NO-SUCH-ORDER"
    assert error_item["shipment_id"] is None
    assert "订单不存在" in error_item["message"]
    assert len(colissimo_mock.labels) == 2


def test_sim500_falls_back_and_is_still_summarised(
    client, session_factory, merchant_id, mock_adapters
) -> None:
    _, colissimo_mock, mondial_mock = mock_adapters
    order_refs = ["BATCH-SIM500", "BATCH-NORMAL"]
    for order_ref in order_refs:
        add_order(session_factory, merchant_id, order_ref)

    response = client.post("/shipments/batch", json=batch_payload(order_refs))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"] == empty_summary(created=2)
    fallback_item, normal_item = body["items"]
    assert fallback_item["outcome"] == "created"
    assert fallback_item["carrier"] == "mondial_relay"
    assert fallback_item["service"] == "mondial_relay_home"
    assert "自动改用" in fallback_item["message"]
    assert normal_item["outcome"] == "created"
    assert normal_item["carrier"] == "colissimo"
    assert len(mondial_mock.labels["OW-DEMO-BATCH-SIM500-F1"]) == 1
    assert len(colissimo_mock.labels["OW-DEMO-BATCH-NORMAL"]) == 1


def test_sim500_over_the_threshold_is_needs_confirmation(
    client, session_factory, merchant_id, mock_adapters
) -> None:
    _, colissimo_mock, mondial_mock = mock_adapters
    add_order(
        session_factory,
        merchant_id,
        "CORSE-SIM500",
        city="Ajaccio",
        postcode="20000",
    )

    response = client.post("/shipments/batch", json=batch_payload(["CORSE-SIM500"]))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"] == empty_summary(needs_confirmation=1)
    item = body["items"][0]
    assert item["outcome"] == "needs_confirmation"
    assert item["carrier"] == "colissimo"
    assert item["shipment_id"] is not None
    assert "需确认" in item["message"]
    assert len(colissimo_mock.labels) == 0
    assert mondial_mock.labels == {}


def test_pickup_is_rejected_for_the_whole_batch(client, session_factory, merchant_id) -> None:
    add_order(session_factory, merchant_id, "BATCH-PICKUP-1")

    cheapest_pickup = client.post(
        "/shipments/batch",
        json=batch_payload(["BATCH-PICKUP-1"], mode="cheapest", delivery_mode="pickup"),
    )
    fixed_pickup = client.post(
        "/shipments/batch",
        json=batch_payload(
            ["BATCH-PICKUP-1"],
            carrier="colissimo",
            service="colissimo_pickup",
        ),
    )

    for response in (cheapest_pickup, fixed_pickup):
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "pickup_not_supported"
        assert "批量出单暂不支持自提" in response.json()["message"]


@pytest.mark.real_auth
def test_api_key_of_another_merchant_is_forbidden(
    client, session_factory, merchant_id, mock_adapters, monkeypatch
) -> None:
    _, colissimo_mock, _ = mock_adapters
    add_merchant(session_factory, "OTHER")
    add_order(session_factory, merchant_id, "BATCH-FORBIDDEN-1")
    monkeypatch.setattr(settings, "merchant_api_keys", "other-key:OTHER")

    response = client.post(
        "/shipments/batch",
        json=batch_payload(["BATCH-FORBIDDEN-1"]),
        headers={"X-API-Key": "other-key"},
    )

    assert response.status_code == 403, response.text
    assert response.json()["code"] == "forbidden"
    assert colissimo_mock.calls == 0
