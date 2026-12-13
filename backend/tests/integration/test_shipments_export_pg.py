"""GET /shipments/export.csv: BOM, columns, Paris day filters and merchant scoping (T019)."""

from __future__ import annotations

import csv
import io
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.core.security import encode_jwt
from app.db.session import get_session
from app.main import app
from app.models import Merchant, Shipment, ShipmentStatus

pytestmark = [pytest.mark.pg, pytest.mark.real_auth]

PARIS = ZoneInfo("Europe/Paris")
API_KEYS = "ka:A,kb:B"
HEADERS_A = {"X-API-Key": "ka"}
HEADERS_B = {"X-API-Key": "kb"}
HEADER = (
    "created_at,merchant_code,order_ref,reference,carrier,service,delivery_mode,"
    "status,tracking_number,tracking_status,price_eur,fallback_reason"
)


def paris(year: int, month: int, day: int, hour: int, minute: int) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=PARIS).astimezone(UTC)


def truncate(session_factory) -> None:
    with session_factory() as session:
        session.execute(
            text(
                "TRUNCATE alerts, tracking_events, shipments, orders, merchants "
                "RESTART IDENTITY CASCADE"
            )
        )
        session.commit()


@pytest.fixture
def session_factory(pg_engine):
    factory = sessionmaker(bind=pg_engine, expire_on_commit=False)
    truncate(factory)
    yield factory
    truncate(factory)


@pytest.fixture(autouse=True)
def _api_keys(monkeypatch):
    monkeypatch.setattr(settings, "merchant_api_keys", API_KEYS)


@pytest.fixture
def seeded(session_factory) -> dict[str, int]:
    with session_factory() as session:
        merchant_a = Merchant(code="A", name="Merchant A", api_key_hash="a" * 64)
        merchant_b = Merchant(code="B", name="Merchant B", api_key_hash="b" * 64)
        session.add_all([merchant_a, merchant_b])
        session.flush()

        shipments = [
            Shipment(
                merchant_id=merchant_a.id,
                order_ref="A-DEC-1",
                reference="REF-A-DEC-1",
                carrier="colissimo",
                service="colissimo_home",
                status=ShipmentStatus.CREATED.value,
                tracking_number="TRACK-A-1",
                tracking_status="in_transit",
                price_eur=Decimal("12.30"),
                fallback_reason="需确认, 差价超限",
                request_hash="h" * 64,
                attempts=1,
                created_at=paris(2026, 12, 1, 10, 0),
            ),
            # 00:30 in Paris is still 2026-12-01 in UTC: the day filter is Paris-based.
            Shipment(
                merchant_id=merchant_a.id,
                order_ref="A-DEC-2-EARLY",
                reference="REF-A-DEC-2-EARLY",
                carrier="mondial_relay",
                service="mondial_relay_pickup",
                status=ShipmentStatus.FAILED.value,
                tracking_number=None,
                tracking_status=None,
                price_eur=Decimal("5.50"),
                fallback_reason=None,
                request_hash="h" * 64,
                attempts=1,
                created_at=paris(2026, 12, 2, 0, 30),
            ),
            Shipment(
                merchant_id=merchant_a.id,
                order_ref="A-DEC-2-LATE",
                reference="REF-A-DEC-2-LATE",
                carrier="colissimo",
                service="unknown_service",
                status=ShipmentStatus.PENDING.value,
                tracking_number=None,
                tracking_status=None,
                price_eur=None,
                fallback_reason=None,
                request_hash="h" * 64,
                attempts=0,
                created_at=paris(2026, 12, 2, 23, 30),
            ),
            Shipment(
                merchant_id=merchant_b.id,
                order_ref="B-DEC-1",
                reference="REF-B-DEC-1",
                carrier="colissimo",
                service="colissimo_pickup",
                status=ShipmentStatus.CREATED.value,
                tracking_number="TRACK-B-1",
                tracking_status="delivered",
                price_eur=Decimal("8.20"),
                fallback_reason=None,
                request_hash="h" * 64,
                attempts=1,
                created_at=paris(2026, 12, 1, 15, 0),
            ),
        ]
        session.add_all(shipments)
        session.commit()
        return {"A": merchant_a.id, "B": merchant_b.id}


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


def parse_csv(response) -> list[dict[str, str]]:
    text = response.content.decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def test_csv_has_bom_header_and_all_columns(client, seeded) -> None:
    response = client.get("/shipments/export.csv", headers=token_headers("viewer"))

    assert response.status_code == 200, response.text
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert response.headers["content-type"].startswith("text/csv")
    assert re.fullmatch(
        r'attachment; filename="shipments-\d{8}\.csv"',
        response.headers["content-disposition"],
    )

    text = response.content.decode("utf-8-sig")
    assert text.splitlines()[0] == HEADER
    rows = parse_csv(response)
    assert len(rows) == 4
    assert set(rows[0]) == set(HEADER.split(","))

    first = next(row for row in rows if row["order_ref"] == "A-DEC-1")
    assert first["created_at"] == "2026-12-01T10:00:00+01:00"
    assert first["merchant_code"] == "A"
    assert first["reference"] == "REF-A-DEC-1"
    assert first["carrier"] == "colissimo"
    assert first["service"] == "colissimo_home"
    assert first["delivery_mode"] == "home"
    assert first["status"] == "created"
    assert first["tracking_number"] == "TRACK-A-1"
    assert first["tracking_status"] == "in_transit"
    assert first["price_eur"] == "12.30"
    assert first["fallback_reason"] == "需确认, 差价超限"

    unknown_service = next(
        row for row in rows if row["order_ref"] == "A-DEC-2-LATE"
    )
    assert unknown_service["delivery_mode"] == ""
    assert unknown_service["price_eur"] == ""


def test_status_and_paris_day_filters(client, seeded) -> None:
    viewer = token_headers("viewer")

    failed = client.get(
        "/shipments/export.csv", params={"status": "failed"}, headers=viewer
    )
    assert failed.status_code == 200, failed.text
    assert [row["order_ref"] for row in parse_csv(failed)] == ["A-DEC-2-EARLY"]

    one_day = client.get(
        "/shipments/export.csv",
        params={"date_from": "2026-12-01", "date_to": "2026-12-01"},
        headers=viewer,
    )
    assert one_day.status_code == 200, one_day.text
    refs = [row["order_ref"] for row in parse_csv(one_day)]
    assert refs == ["A-DEC-1", "B-DEC-1"]
    # A-DEC-2-EARLY is 2026-12-01 23:30 UTC, but 2026-12-02 in Paris.
    assert "A-DEC-2-EARLY" not in refs

    second_day = client.get(
        "/shipments/export.csv",
        params={"date_from": "2026-12-02", "date_to": "2026-12-02"},
        headers=viewer,
    )
    assert [row["order_ref"] for row in parse_csv(second_day)] == [
        "A-DEC-2-EARLY",
        "A-DEC-2-LATE",
    ]

    merchant = client.get(
        "/shipments/export.csv", params={"merchant_code": "A"}, headers=viewer
    )
    assert [row["merchant_code"] for row in parse_csv(merchant)] == ["A", "A", "A"]


def test_api_key_is_forced_to_its_own_merchant(client, seeded) -> None:
    own = client.get("/shipments/export.csv", headers=HEADERS_A)
    assert own.status_code == 200, own.text
    rows = parse_csv(own)
    assert len(rows) == 3
    assert {row["merchant_code"] for row in rows} == {"A"}

    own_b = client.get(
        "/shipments/export.csv", params={"merchant_code": "B"}, headers=HEADERS_B
    )
    assert own_b.status_code == 200, own_b.text
    assert {row["merchant_code"] for row in parse_csv(own_b)} == {"B"}

    foreign = client.get(
        "/shipments/export.csv", params={"merchant_code": "A"}, headers=HEADERS_B
    )
    assert foreign.status_code == 403, foreign.text
    assert foreign.json()["code"] == "forbidden"
