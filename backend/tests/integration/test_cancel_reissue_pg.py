"""Cancel and reissue shipments against PostgreSQL (ADR 0006)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_registry, get_shipping_service
from app.carriers.base import (
    Address,
    CarrierAdapter,
    Label,
    LabelRequest,
    PickupPoint,
    TrackingEvent,
)
from app.carriers.errors import CancelNotSupported, PermanentError
from app.config import settings
from app.core.security import encode_jwt
from app.db.session import get_session
from app.main import app
from app.models import Alert, Merchant, Order, Shipment, ShipmentStatus
from app.rating.pipeline import Parcel
from app.shipping.quoting import quote_for_request
from app.shipping.service import ShipmentRequest, ShippingService
from app.tracking.rules import AlertType

pytestmark = pytest.mark.pg

MERCHANT_CODE = "DEMO"
SENDER = Address(
    name="Entrepot Demo",
    company="ENTREPOT DEMO",
    line1="12 rue des Docks",
    postcode="93200",
    city="Saint-Denis",
)
RECIPIENT = Address(
    name="Camille Martin",
    line1="3 cours Napoleon",
    postcode="20000",
    city="Ajaccio",
)
PARCEL = Parcel(Decimal("2.3"), Decimal("30"), Decimal("20"), Decimal("15"))


class RecordingAdapter(CarrierAdapter):
    """Fake adapter that records create/cancel calls and can fail on demand."""

    def __init__(
        self,
        code: str = "colissimo",
        *,
        create_effects: list[object] | None = None,
        cancel_effect: Exception | None = None,
    ) -> None:
        self.code = code
        self.create_effects = list(create_effects or [])
        self.cancel_effect = cancel_effect
        self.create_calls = 0
        self.cancel_calls: list[tuple[str, str | None]] = []

    def create_label(self, request: LabelRequest) -> Label:
        self.create_calls += 1
        effect = self.create_effects.pop(0) if self.create_effects else None
        if isinstance(effect, Exception):
            raise effect
        return Label(self.code, request.reference, f"TRACK-{self.code}-{self.create_calls}")

    def cancel_label(self, reference: str, tracking_number: str | None) -> None:
        self.cancel_calls.append((reference, tracking_number))
        if self.cancel_effect is not None:
            raise self.cancel_effect

    def track(self, tracking_number: str) -> list[TrackingEvent]:
        return []

    def find_pickup_points(
        self, postcode: str, country: str = "FR", limit: int = 10
    ) -> list[PickupPoint]:
        return []


def add_merchant(session_factory, code: str = MERCHANT_CODE) -> int:
    with session_factory() as session:
        merchant = Merchant(code=code, name=f"商户 {code}", api_key_hash="x" * 64)
        session.add(merchant)
        session.commit()
        return merchant.id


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


def add_shipment(
    session_factory,
    merchant_id: int,
    order_ref: str,
    *,
    status: ShipmentStatus,
    tracking_number: str | None = None,
    reference: str | None = None,
) -> int:
    with session_factory() as session:
        shipment = Shipment(
            merchant_id=merchant_id,
            order_ref=order_ref,
            reference=reference or f"REF-{order_ref}",
            carrier="colissimo",
            service="colissimo_home",
            status=status.value,
            tracking_number=tracking_number,
            request_hash="h" * 64,
            attempts=1,
        )
        session.add(shipment)
        session.commit()
        return shipment.id


def make_request(merchant_id: int, order_ref: str) -> ShipmentRequest:
    return ShipmentRequest(
        merchant_id=merchant_id,
        merchant_code=MERCHANT_CODE,
        order_ref=order_ref,
        carrier="colissimo",
        service="colissimo_home",
        sender=SENDER,
        recipient=RECIPIENT,
        parcel=PARCEL,
        price_eur=Decimal("12.34"),
    )


def shipment_payload(order_ref: str, **overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "merchant_code": MERCHANT_CODE,
        "order_ref": order_ref,
        "carrier": "colissimo",
        "service": "colissimo_home",
    }
    values.update(overrides)
    return values


@pytest.fixture
def session_factory(pg_engine):
    return sessionmaker(bind=pg_engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
def clean_db(pg_engine):
    def truncate() -> None:
        with pg_engine.begin() as connection:
            connection.execute(
                text(
                    "TRUNCATE alerts, tracking_events, shipments, orders, merchants "
                    "RESTART IDENTITY CASCADE"
                )
            )

    truncate()
    yield
    truncate()


@pytest.fixture
def merchant_id(session_factory) -> int:
    return add_merchant(session_factory)


@pytest.fixture
def client_factory(session_factory):
    clients: list[TestClient] = []

    def make(adapters):
        service = ShippingService(
            session_factory,
            adapters,
            wait_timeout=1.0,
            poll_interval=0.01,
            quoter=quote_for_request,
        )

        def override_get_session():
            with session_factory() as session:
                yield session

        app.dependency_overrides[get_session] = override_get_session
        app.dependency_overrides[get_shipping_service] = lambda: service
        app.dependency_overrides[get_registry] = lambda: adapters
        client = TestClient(app)
        clients.append(client)
        return client

    yield make
    app.dependency_overrides.clear()
    for client in clients:
        client.close()


def token_headers(role: str) -> dict[str, str]:
    token = encode_jwt(
        {
            "sub": role,
            "role": role,
            "exp": int((datetime.now(UTC) + timedelta(hours=1)).timestamp()),
        },
        settings.jwt_secret,
    )
    return {"Authorization": f"Bearer {token}"}


def test_created_shipment_cancel_reissue_and_history(
    client_factory, session_factory, merchant_id
) -> None:
    order_id = add_order(session_factory, merchant_id, "CANCEL-1")
    adapter = RecordingAdapter()
    client = client_factory({"colissimo": adapter})

    first = client.post("/shipments", json=shipment_payload("CANCEL-1"))
    assert first.status_code == 201, first.text
    first_body = first.json()
    assert first_body["cancelled_at"] is None
    assert first_body["reference"] == "OW-DEMO-CANCEL-1"

    cancelled = client.post(
        f"/shipments/{first_body['id']}/cancel",
        json={"reason": "地址写错"},
    )
    assert cancelled.status_code == 200, cancelled.text
    cancelled_body = cancelled.json()
    assert cancelled_body["status"] == "cancelled"
    assert cancelled_body["cancelled_at"] is not None
    assert cancelled_body["label_url"] is None
    assert adapter.cancel_calls == [
        (first_body["reference"], first_body["tracking_number"])
    ]

    detail = client.get(f"/shipments/{first_body['id']}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["cancelled_at"] == cancelled_body["cancelled_at"]

    second = client.post("/shipments", json=shipment_payload("CANCEL-1"))
    assert second.status_code == 201, second.text
    second_body = second.json()
    assert second_body["id"] != first_body["id"]
    assert second_body["reference"] == "OW-DEMO-CANCEL-1-R1"
    assert second_body["status"] == "created"

    history = client.get(f"/orders/{order_id}/shipments")
    assert history.status_code == 200, history.text
    rows = history.json()
    assert [row["id"] for row in rows] == [second_body["id"], first_body["id"]]
    assert [row["status"] for row in rows] == ["created", "cancelled"]
    assert rows[1]["cancelled_at"] is not None

    assert (
        client.post(
            f"/shipments/{second_body['id']}/cancel",
            json={"reason": "换渠道"},
        ).status_code
        == 200
    )
    third = client.post("/shipments", json=shipment_payload("CANCEL-1"))
    assert third.status_code == 201, third.text
    assert third.json()["reference"] == "OW-DEMO-CANCEL-1-R2"

    with session_factory() as session:
        old = session.get(Shipment, first_body["id"])
        assert old is not None
        assert old.status == ShipmentStatus.CANCELLED.value
        assert old.cancelled_at is not None
        assert session.scalar(select(func.count()).select_from(Shipment)) == 3


def test_cancel_stores_reason_and_operator_and_exposes_order_id(
    client_factory, session_factory, merchant_id
) -> None:
    order_id = add_order(session_factory, merchant_id, "CANCEL-META-1")
    adapter = RecordingAdapter()
    client = client_factory({"colissimo": adapter})

    created = client.post("/shipments", json=shipment_payload("CANCEL-META-1"))
    assert created.status_code == 201, created.text
    created_body = created.json()
    assert created_body["order_id"] == order_id
    assert created_body["cancel_reason"] is None
    assert created_body["cancelled_by"] is None

    shipment_id = created_body["id"]
    before = client.get(f"/shipments/{shipment_id}")
    assert before.status_code == 200, before.text
    assert before.json()["order_id"] == order_id
    assert before.json()["cancel_reason"] is None
    assert before.json()["cancelled_by"] is None

    cancelled = client.post(
        f"/shipments/{shipment_id}/cancel",
        json={"reason": "  地址写错  "},
    )
    assert cancelled.status_code == 200, cancelled.text
    cancelled_body = cancelled.json()
    assert cancelled_body["order_id"] == order_id
    assert cancelled_body["cancel_reason"] == "地址写错"
    assert cancelled_body["cancelled_by"] == "test-operator"

    detail = client.get(f"/shipments/{shipment_id}")
    assert detail.status_code == 200, detail.text
    detail_body = detail.json()
    assert detail_body["order_id"] == order_id
    assert detail_body["cancel_reason"] == "地址写错"
    assert detail_body["cancelled_by"] == "test-operator"

    history = client.get(f"/orders/{order_id}/shipments")
    assert history.status_code == 200, history.text
    rows = history.json()
    assert len(rows) == 1
    assert rows[0]["order_id"] == order_id
    assert rows[0]["cancel_reason"] == "地址写错"
    assert rows[0]["cancelled_by"] == "test-operator"


def test_failed_shipment_can_be_cancelled_without_a_carrier_cancel(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "CANCEL-FAILED-1")
    adapter = RecordingAdapter(
        create_effects=[PermanentError("colissimo", "address rejected")]
    )
    client = client_factory({"colissimo": adapter})

    failed = client.post("/shipments", json=shipment_payload("CANCEL-FAILED-1"))
    assert failed.status_code == 200, failed.text
    failed_body = failed.json()
    assert failed_body["status"] == "failed"

    cancelled = client.post(
        f"/shipments/{failed_body['id']}/cancel",
        json={"reason": "不再发货"},
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancelled_at"] is not None
    assert adapter.cancel_calls == []

    reissued = client.post("/shipments", json=shipment_payload("CANCEL-FAILED-1"))
    assert reissued.status_code == 201, reissued.text
    assert reissued.json()["reference"] == "OW-DEMO-CANCEL-FAILED-1-R1"


@pytest.mark.parametrize(
    "status",
    [
        ShipmentStatus.PENDING,
        ShipmentStatus.CREATING,
        ShipmentStatus.UNKNOWN,
        ShipmentStatus.CANCELLED,
    ],
)
def test_only_created_and_failed_shipments_are_cancellable(
    client_factory, session_factory, merchant_id, status
) -> None:
    shipment_id = add_shipment(
        session_factory,
        merchant_id,
        f"CANCEL-{status.value.upper()}",
        status=status,
    )
    client = client_factory({"colissimo": RecordingAdapter()})

    response = client.post(
        f"/shipments/{shipment_id}/cancel",
        json={"reason": "试图作废"},
    )

    assert response.status_code == 409, response.text
    assert response.json()["code"] == "not_cancellable"
    with session_factory() as session:
        shipment = session.get(Shipment, shipment_id)
        assert shipment is not None
        assert shipment.status == status.value
        assert shipment.cancelled_at is None


def test_cancel_closes_open_alerts(
    client_factory, session_factory, merchant_id
) -> None:
    shipment_id = add_shipment(
        session_factory,
        merchant_id,
        "CANCEL-ALERTS-1",
        status=ShipmentStatus.CREATED,
        tracking_number="TRACK-ALERTS-1",
    )
    client = client_factory({"colissimo": RecordingAdapter()})
    now = datetime.now(UTC)
    with session_factory() as session:
        session.add_all(
            [
                Alert(
                    shipment_id=shipment_id,
                    alert_type=AlertType.STALE.value,
                    state="open",
                    detail="超时未更新",
                    opened_at=now,
                ),
                Alert(
                    shipment_id=shipment_id,
                    alert_type=AlertType.DELIVERY_FAILED.value,
                    state="open",
                    detail="派送失败",
                    opened_at=now,
                ),
                Alert(
                    shipment_id=shipment_id,
                    alert_type=AlertType.RETURNED.value,
                    state="resolved",
                    detail="已处理",
                    opened_at=now,
                    resolved_at=now,
                ),
            ]
        )
        session.commit()

    response = client.post(
        f"/shipments/{shipment_id}/cancel",
        json={"reason": "包裹退回仓库"},
    )

    assert response.status_code == 200, response.text
    with session_factory() as session:
        alerts = session.scalars(
            select(Alert).where(Alert.shipment_id == shipment_id)
        ).all()
        by_type = {alert.alert_type: alert for alert in alerts}
        assert by_type[AlertType.STALE.value].state == "resolved"
        assert by_type[AlertType.STALE.value].resolved_at is not None
        assert by_type[AlertType.DELIVERY_FAILED.value].state == "resolved"
        assert by_type[AlertType.DELIVERY_FAILED.value].resolved_at is not None
        returned = by_type[AlertType.RETURNED.value]
        assert returned.state == "resolved"
        assert returned.resolved_at == now


def test_old_idempotency_key_replays_the_cancelled_shipment(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "CANCEL-IDEM-1")
    adapter = RecordingAdapter()
    client = client_factory({"colissimo": adapter})
    headers = {"Idempotency-Key": "cancel-idem-key"}
    payload = shipment_payload("CANCEL-IDEM-1")

    first = client.post("/shipments", json=payload, headers=headers)
    assert first.status_code == 201, first.text
    first_body = first.json()
    assert (
        client.post(
            f"/shipments/{first_body['id']}/cancel",
            json={"reason": "作废重出"},
        ).status_code
        == 200
    )

    replay = client.post("/shipments", json=payload, headers=headers)

    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == first_body["id"]
    assert replay.json()["status"] == "cancelled"
    assert adapter.create_calls == 1

    # A reissue without a key creates a new row; the old key still replays the old one.
    reissued = client.post("/shipments", json=payload)
    assert reissued.status_code == 201, reissued.text
    assert reissued.json()["reference"] == "OW-DEMO-CANCEL-IDEM-1-R1"
    replay_again = client.post("/shipments", json=payload, headers=headers)
    assert replay_again.status_code == 200, replay_again.text
    assert replay_again.json()["id"] == first_body["id"]
    assert replay_again.json()["status"] == "cancelled"

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Shipment)) == 2


def test_concurrent_reissue_creates_only_one_active_shipment(
    session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "CANCEL-RACE-1")
    adapter = RecordingAdapter()
    service = ShippingService(
        session_factory,
        {"colissimo": adapter},
        wait_timeout=10.0,
        poll_interval=0.02,
    )
    request = make_request(merchant_id, "CANCEL-RACE-1")

    created = service.create(request)
    assert created.status is ShipmentStatus.CREATED
    cancelled = service.cancel(created.shipment_id, "并发重出测试")
    assert cancelled.status is ShipmentStatus.CANCELLED

    barrier = threading.Barrier(2)
    results: list = []
    errors: list[Exception] = []
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        try:
            outcome = service.create(request)
        except Exception as exc:  # noqa: BLE001 - surfaced by the assertions below
            with lock:
                errors.append(exc)
            return
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert not any(thread.is_alive() for thread in threads)
    assert errors == []
    assert len(results) == 2
    assert adapter.create_calls == 2  # initial label + exactly one reissue
    assert len({result.shipment_id for result in results}) == 1
    assert {result.status for result in results} == {ShipmentStatus.CREATED}
    assert {result.reference for result in results} == {"OW-DEMO-CANCEL-RACE-1-R1"}

    with session_factory() as session:
        rows = session.scalars(
            select(Shipment).where(
                Shipment.merchant_id == merchant_id,
                Shipment.order_ref == "CANCEL-RACE-1",
            )
        ).all()
        assert sorted(row.status for row in rows) == ["cancelled", "created"]
        assert sum(row.status != "cancelled" for row in rows) == 1


def test_cancel_not_supported_still_cancels_and_records_a_note(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "CANCEL-UNSUPPORTED-1")
    adapter = RecordingAdapter(
        cancel_effect=CancelNotSupported("colissimo", "online cancellation is not supported")
    )
    client = client_factory({"colissimo": adapter})

    created = client.post("/shipments", json=shipment_payload("CANCEL-UNSUPPORTED-1"))
    assert created.status_code == 201, created.text

    response = client.post(
        f"/shipments/{created.json()['id']}/cancel",
        json={"reason": "需线下作废"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "cancelled"
    assert body["cancelled_at"] is not None
    assert body["last_error"] == "渠道不支持在线作废，需到渠道后台手动作废"
    assert len(adapter.cancel_calls) == 1


def test_other_carrier_error_leaves_the_shipment_created(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "CANCEL-CARRIER-ERROR-1")
    adapter = RecordingAdapter(cancel_effect=PermanentError("colissimo", "cancel rejected"))
    client = client_factory({"colissimo": adapter})

    created = client.post("/shipments", json=shipment_payload("CANCEL-CARRIER-ERROR-1"))
    assert created.status_code == 201, created.text

    response = client.post(
        f"/shipments/{created.json()['id']}/cancel",
        json={"reason": "作废"},
    )

    assert response.status_code == 502, response.text
    assert response.json()["code"] == "carrier_error"
    with session_factory() as session:
        shipment = session.get(Shipment, created.json()["id"])
        assert shipment is not None
        assert shipment.status == ShipmentStatus.CREATED.value
        assert shipment.cancelled_at is None


def test_batch_can_reissue_after_a_cancel(
    client_factory, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "CANCEL-BATCH-1")
    client = client_factory({"colissimo": RecordingAdapter()})

    created = client.post("/shipments", json=shipment_payload("CANCEL-BATCH-1"))
    assert created.status_code == 201, created.text
    assert (
        client.post(
            f"/shipments/{created.json()['id']}/cancel",
            json={"reason": "改走批量"},
        ).status_code
        == 200
    )

    response = client.post(
        "/shipments/batch",
        json={
            "merchant_code": MERCHANT_CODE,
            "order_refs": ["CANCEL-BATCH-1"],
            "mode": "fixed",
            "carrier": "colissimo",
            "service": "colissimo_home",
        },
    )

    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["outcome"] == "created"
    assert item["shipment_id"] != created.json()["id"]
    with session_factory() as session:
        shipment = session.get(Shipment, item["shipment_id"])
        assert shipment is not None
        assert shipment.reference == "OW-DEMO-CANCEL-BATCH-1-R1"


@pytest.mark.real_auth
def test_another_merchants_cancel_and_history_are_hidden(
    client_factory, session_factory, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "merchant_api_keys", "ka:A,kb:B")
    merchant_a = add_merchant(session_factory, "A")
    add_merchant(session_factory, "B")
    order_id = add_order(session_factory, merchant_a, "CANCEL-ISOLATION-1")
    adapter = RecordingAdapter()
    service = ShippingService(session_factory, {"colissimo": adapter})
    created = service.create(make_request(merchant_a, "CANCEL-ISOLATION-1"))
    client = client_factory({"colissimo": adapter})
    headers_b = {"X-API-Key": "kb"}

    cancel = client.post(
        f"/shipments/{created.shipment_id}/cancel",
        json={"reason": "别家商户"},
        headers=headers_b,
    )
    history = client.get(f"/orders/{order_id}/shipments", headers=headers_b)

    assert cancel.status_code == 404, cancel.text
    assert cancel.json()["code"] == "shipment_not_found"
    assert history.status_code == 404, history.text
    assert history.json()["code"] == "order_not_found"
    with session_factory() as session:
        shipment = session.get(Shipment, created.shipment_id)
        assert shipment is not None
        assert shipment.status == ShipmentStatus.CREATED.value

    viewer = client.get(f"/orders/{order_id}/shipments", headers=token_headers("viewer"))
    assert viewer.status_code == 200, viewer.text
    assert [row["id"] for row in viewer.json()] == [created.shipment_id]
