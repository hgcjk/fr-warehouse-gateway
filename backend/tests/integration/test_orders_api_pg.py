"""Orders import / list API against PostgreSQL.

These tests need a real database because the import uses
``INSERT ... ON CONFLICT (merchant_id, order_ref) DO NOTHING``.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.db.session import get_session
from app.main import app
from app.models import Merchant, Order, Shipment, ShipmentStatus

pytestmark = pytest.mark.pg

MERCHANT_CODE = "DEMO"
CSV_HEADER = (
    "order_ref,recipient_name,address_line,city,postcode,country,"
    "weight_kg,length_cm,width_cm,height_cm"
)


def order_payload(order_ref: str, **overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "order_ref": order_ref,
        "recipient_name": "Camille Martin",
        "address_line": "14 rue de la Roquette",
        "city": "Paris",
        "postcode": "75011",
        "country": "FR",
        "weight_kg": "1.250",
        "length_cm": "30.0",
        "width_cm": "20.0",
        "height_cm": "15.0",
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
                text("TRUNCATE shipments, orders, merchants RESTART IDENTITY CASCADE")
            )

    truncate()
    yield
    truncate()


@pytest.fixture
def merchant_id(clean_db, session_factory) -> int:
    with session_factory() as session:
        merchant = Merchant(code=MERCHANT_CODE, name="演示商户", api_key_hash="x" * 64)
        session.add(merchant)
        session.commit()
        return merchant.id


@pytest.fixture
def client(session_factory):
    def override_get_session():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def add_shipment(
    session_factory,
    merchant_id: int,
    order_ref: str,
    *,
    status: ShipmentStatus = ShipmentStatus.CREATED,
    tracking_number: str | None = "TRACK-1",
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
            reference=f"REF-{order_ref}",
            carrier="colissimo",
            service="colissimo_home",
            status=status.value,
            tracking_number=tracking_number,
            request_hash="h" * 64,
            attempts=0,
        )
        session.add(shipment)
        session.commit()
        return shipment.id


def import_json(client: TestClient, orders: list[dict[str, object]]):
    return client.post(
        "/orders/import",
        json={"merchant_code": MERCHANT_CODE, "orders": orders},
    )


def test_json_import_counts_created_orders(client, merchant_id, session_factory) -> None:
    response = import_json(client, [order_payload("A001"), order_payload("A002")])

    assert response.status_code == 200, response.text
    assert response.json() == {"created": 2, "skipped": [], "errors": []}
    with session_factory() as session:
        orders = session.scalars(select(Order)).all()
        assert {order.order_ref for order in orders} == {"A001", "A002"}
        assert {order.merchant_id for order in orders} == {merchant_id}


def test_duplicate_orders_are_skipped(client, merchant_id) -> None:
    assert import_json(client, [order_payload("A001")]).json()["created"] == 1

    response = import_json(
        client,
        [order_payload("A001"), order_payload("A001"), order_payload("A002")],
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 1
    assert len(body["skipped"]) == 2
    assert {issue["order_ref"] for issue in body["skipped"]} == {"A001"}
    assert {issue["row"] for issue in body["skipped"]} == {1, 2}
    assert all("订单" in issue["reason"] for issue in body["skipped"])


def test_unknown_merchant_is_a_unified_404(client, merchant_id) -> None:
    response = client.post(
        "/orders/import",
        json={"merchant_code": "NOPE", "orders": [order_payload("A001")]},
    )

    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "merchant_not_found"
    assert body["message"]
    assert body["details"] is None


def test_csv_import_accepts_bom_and_reports_bad_rows(
    client, merchant_id, session_factory
) -> None:
    rows = [
        "CSV-1,Lea Moreau,12 rue Napoleon,Bastia,20200,FR,2.4,30.0,20.0,10.0",
        "CSV-2,Hugo Petit,5 boulevard Sampiero,Ajaccio,20000,FR,not-a-number,,,",
        "CSV-3,Emma Dubois,21 rue du Vieux Port,Marseille,13001,FR,0.4,,,",
    ]
    content = "\ufeff" + "\n".join([CSV_HEADER, *rows]) + "\n"

    response = client.post(
        "/orders/import.csv",
        data={"merchant_code": MERCHANT_CODE},
        files={"file": ("orders.csv", content.encode("utf-8"), "text/csv")},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 2
    assert body["skipped"] == []
    assert len(body["errors"]) == 1
    assert body["errors"][0]["row"] == 2
    assert body["errors"][0]["order_ref"] == "CSV-2"
    assert "重量" in body["errors"][0]["reason"]
    with session_factory() as session:
        assert set(session.scalars(select(Order.order_ref)).all()) == {"CSV-1", "CSV-3"}


def test_list_paginates_with_total(client, merchant_id) -> None:
    orders = [order_payload(f"PAGE-{index}") for index in range(5)]
    assert import_json(client, orders).json()["created"] == 5

    pages = []
    for page in (1, 2, 3):
        response = client.get(
            "/orders",
            params={"merchant_code": MERCHANT_CODE, "page": page, "page_size": 2},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == 5
        assert body["page"] == page
        assert body["page_size"] == 2
        pages.append(body["items"])

    assert [len(items) for items in pages] == [2, 2, 1]
    items = [item for page_items in pages for item in page_items]
    assert len({item["order_ref"] for item in items}) == 5
    ids = [item["id"] for item in items]
    assert ids == sorted(ids, reverse=True)
    assert all(item["shipment"] is None for item in items)


def test_list_searches_ref_and_recipient_case_insensitively(client, merchant_id) -> None:
    import_json(
        client,
        [
            order_payload("PARIS-1", recipient_name="Camille Martin"),
            order_payload("LYON-2", recipient_name="Lucas Bernard"),
        ],
    )

    def refs(query: str) -> list[str]:
        response = client.get("/orders", params={"merchant_code": MERCHANT_CODE, "q": query})
        assert response.status_code == 200, response.text
        return [item["order_ref"] for item in response.json()["items"]]

    assert refs("camille") == ["PARIS-1"]
    assert refs("paris-") == ["PARIS-1"]
    assert refs("BERNARD") == ["LYON-2"]


def test_list_filters_by_shipment_status(client, merchant_id, session_factory) -> None:
    import_json(client, [order_payload("SHIPPED"), order_payload("UNSHIPPED")])
    add_shipment(session_factory, merchant_id, "SHIPPED")

    def refs(status: str) -> list[str]:
        response = client.get(
            "/orders",
            params={"merchant_code": MERCHANT_CODE, "status": status},
        )
        assert response.status_code == 200, response.text
        return [item["order_ref"] for item in response.json()["items"]]

    assert refs("none") == ["UNSHIPPED"]
    assert refs("created") == ["SHIPPED"]


def test_list_includes_the_shipment_summary(client, merchant_id, session_factory) -> None:
    import_json(client, [order_payload("WITH-SHIPMENT")])
    shipment_id = add_shipment(
        session_factory,
        merchant_id,
        "WITH-SHIPMENT",
        status=ShipmentStatus.CREATED,
        tracking_number="6A12345678901",
    )

    response = client.get("/orders", params={"merchant_code": MERCHANT_CODE})

    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["shipment"] == {
        "id": shipment_id,
        "status": "created",
        "carrier": "colissimo",
        "service": "colissimo_home",
        "tracking_number": "6A12345678901",
    }
