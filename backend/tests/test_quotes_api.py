"""POST /quotes against the demo tariffs in fixtures/tariffs (week 1 gate)."""

from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

AJACCIO = {
    "weight_kg": "2.3",
    "length_cm": "30",
    "width_cm": "20",
    "height_cm": "15",
    "postcode": "20000",
    "quote_date": "2026-12-13",
}


def post(**changes):
    resp = client.post("/quotes", json={**AJACCIO, **changes})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_gate_ajaccio_sorted_by_price_with_corsica_surcharge():
    body = post()
    assert body["zone"] == "corsica"
    prices = [D(q["price_eur"]) for q in body["available"]]
    assert prices == sorted(prices)
    assert [(q["service"], q["price_eur"]) for q in body["available"]] == [
        ("mondial_relay_pickup", "8.70"),
        ("colissimo_pickup", "9.20"),
        ("colissimo_home", "9.90"),
        ("mondial_relay_home", "15.63"),
    ]
    mr = body["available"][0]
    assert {"step": "surcharge", "label": "Supplément Corse", "amount": "2.50"} in mr["breakdown"]
    assert body["unavailable"] == []


def test_same_parcel_to_paris_has_no_corsica_surcharge():
    body = post(postcode="75001")
    assert body["zone"] == "mainland"
    assert body["available"][0]["service"] == "mondial_relay_pickup"
    assert body["available"][0]["price_eur"] == "6.20"
    for q in body["available"]:
        assert all("Corse" not in line["label"] for line in q["breakdown"])


def test_reunion_only_colissimo_home():
    body = post(postcode="97400")
    assert [q["service"] for q in body["available"]] == ["colissimo_home"]
    assert body["available"][0]["price_eur"] == "21.90"  # 9.90 + overseas base 12.00
    assert {u["service"]: u["reason_code"] for u in body["unavailable"]} == {
        "colissimo_pickup": "zone_not_served",
        "mondial_relay_pickup": "zone_not_served",
        "mondial_relay_home": "zone_not_served",
    }


def test_too_heavy_for_everyone():
    body = post(weight_kg="31", postcode="75001")
    assert body["available"] == []
    assert {u["reason_code"] for u in body["unavailable"]} == {"too_heavy"}


@pytest.mark.parametrize(
    ("weight", "colissimo_home"),
    [("2.999", "9.90"), ("3.000", "9.90"), ("3.001", "12.40")],
)
def test_band_boundary_through_api(weight, colissimo_home):
    body = post(weight_kg=weight, postcode="75001", length_cm=None, width_cm=None, height_cm=None)
    prices = {q["service"]: q["price_eur"] for q in body["available"]}
    assert prices["colissimo_home"] == colissimo_home


def test_historical_quote_uses_old_tariff_version():
    body = post(postcode="75001", quote_date="2026-06-14")
    mr = next(q for q in body["available"] if q["service"] == "mondial_relay_pickup")
    assert mr["price_eur"] == "5.95"
    assert mr["tariff_valid_from"] == "2026-01-01"


def test_future_quote_uses_2027_tariff():
    body = post(postcode="75001", quote_date="2027-01-01")
    home = next(q for q in body["available"] if q["service"] == "colissimo_home")
    assert home["price_eur"] == "10.31"


def test_filter_by_delivery_mode_and_carrier():
    body = post(delivery_mode="home", carriers=["colissimo"])
    assert [q["service"] for q in body["available"]] == ["colissimo_home"]


def test_unsupported_destination():
    body = post(postcode="98800")
    assert body["zone"] == "unsupported"
    assert body["available"] == []


def test_default_quote_date_is_today():
    payload = {k: v for k, v in AJACCIO.items() if k != "quote_date"}
    assert client.post("/quotes", json=payload).json()["quote_date"]


@pytest.mark.parametrize(
    "changes",
    [{"weight_kg": "0"}, {"weight_kg": "-1"}, {"postcode": ""}, {"delivery_mode": "drone"}],
)
def test_invalid_requests_rejected(changes):
    assert client.post("/quotes", json={**AJACCIO, **changes}).status_code == 422
