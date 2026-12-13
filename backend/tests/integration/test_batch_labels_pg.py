"""Merged batch label PDF against PostgreSQL (T020)."""

from __future__ import annotations

import re
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_registry, get_shipping_service
from app.config import settings
from app.db.session import get_session
from app.main import app
from app.models import Merchant, Order, Shipment, ShipmentStatus
from app.shipping.quoting import quote_for_request
from app.shipping.service import ShippingService
from tests.integration.test_shipping_fallback_pg import FakeAdapter

pytestmark = pytest.mark.pg


def add_merchant(session_factory, code: str) -> int:
    with session_factory() as session:
        merchant = Merchant(code=code, name=f"商户 {code}", api_key_hash="x" * 64)
        session.add(merchant)
        session.commit()
        return merchant.id


def add_order(session_factory, merchant_id: int, order_ref: str) -> int:
    with session_factory() as session:
        order = Order(
            merchant_id=merchant_id,
            order_ref=order_ref,
            recipient_name="Camille Martin",
            address_line="14 rue de la Roquette",
            city="Paris",
            postcode="75011",
            country="FR",
            weight_kg=Decimal("2.300"),
            length_cm=Decimal("30.0"),
            width_cm=Decimal("20.0"),
            height_cm=Decimal("15.0"),
        )
        session.add(order)
        session.commit()
        return order.id


def add_shipment(
    session_factory,
    merchant_id: int,
    merchant_code: str,
    order_ref: str,
    *,
    status: ShipmentStatus,
) -> int:
    with session_factory() as session:
        order = session.scalar(
            select(Order).where(
                Order.merchant_id == merchant_id,
                Order.order_ref == order_ref,
            )
        )
        assert order is not None
        shipment = Shipment(
            merchant_id=merchant_id,
            order_ref=order_ref,
            order_id=order.id,
            reference=f"OW-{merchant_code}-{order_ref}",
            carrier="colissimo",
            service="colissimo_home",
            status=status.value,
            tracking_number=(
                f"TRACK-{order_ref}" if status is ShipmentStatus.CREATED else None
            ),
            price_eur=Decimal("9.90"),
            request_hash="h" * 64,
            attempts=1,
        )
        session.add(shipment)
        session.commit()
        return shipment.id


def page_count(pdf: bytes) -> int:
    return len(re.findall(rb"/Type /Page\b", pdf))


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
    return add_merchant(session_factory, "DEMO")


@pytest.fixture
def client(session_factory):
    adapters = {"colissimo": FakeAdapter("colissimo")}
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
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_shipping_service, None)
        app.dependency_overrides.pop(get_registry, None)


def test_batch_pdf_has_one_page_per_printable_shipment(
    client, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "BATCH-LABEL-1")
    add_order(session_factory, merchant_id, "BATCH-LABEL-2")
    add_order(session_factory, merchant_id, "BATCH-LABEL-3")
    first = add_shipment(
        session_factory, merchant_id, "DEMO", "BATCH-LABEL-1",
        status=ShipmentStatus.CREATED,
    )
    failed = add_shipment(
        session_factory, merchant_id, "DEMO", "BATCH-LABEL-2",
        status=ShipmentStatus.FAILED,
    )
    second = add_shipment(
        session_factory, merchant_id, "DEMO", "BATCH-LABEL-3",
        status=ShipmentStatus.CREATED,
    )

    response = client.post(
        "/shipments/labels/batch.pdf",
        json={"shipment_ids": [first, failed, second, 999999]},
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/pdf")
    assert response.headers["x-skipped-shipments"] == f"{failed},999999"
    pdf = response.content
    assert pdf.startswith(b"%PDF")
    assert page_count(pdf) == 2


def test_batch_pdf_is_409_when_nothing_is_printable(
    client, session_factory, merchant_id
) -> None:
    add_order(session_factory, merchant_id, "BATCH-LABEL-FAILED")
    failed = add_shipment(
        session_factory, merchant_id, "DEMO", "BATCH-LABEL-FAILED",
        status=ShipmentStatus.FAILED,
    )

    response = client.post(
        "/shipments/labels/batch.pdf",
        json={"shipment_ids": [failed, 999999]},
    )

    assert response.status_code == 409, response.text
    assert response.json()["code"] == "no_printable_labels"


@pytest.mark.real_auth
def test_another_merchants_shipment_is_skipped_like_a_missing_one(
    client, session_factory, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "merchant_api_keys", "ka:A,kb:B")
    merchant_a = add_merchant(session_factory, "A")
    merchant_b = add_merchant(session_factory, "B")
    add_order(session_factory, merchant_a, "A-LABEL")
    add_order(session_factory, merchant_b, "B-LABEL")
    foreign = add_shipment(
        session_factory, merchant_a, "A", "A-LABEL",
        status=ShipmentStatus.CREATED,
    )
    own = add_shipment(
        session_factory, merchant_b, "B", "B-LABEL",
        status=ShipmentStatus.CREATED,
    )
    headers = {"X-API-Key": "kb"}

    response = client.post(
        "/shipments/labels/batch.pdf",
        json={"shipment_ids": [foreign, own]},
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.headers["x-skipped-shipments"] == str(foreign)
    pdf = response.content
    assert page_count(pdf) == 1
