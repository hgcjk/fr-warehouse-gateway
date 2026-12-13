"""GET /tariffs returns every loaded service with string-encoded Decimal amounts."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _money_fields(item: dict) -> list[str]:
    return [
        item["max_weight_kg"],
        item["minimum_charge"],
        *item["zones"].values(),
    ]


def test_returns_every_loaded_service_with_string_amounts() -> None:
    response = client.get("/tariffs")

    assert response.status_code == 200, response.text
    body = response.json()
    assert {item["service"] for item in body} == {
        "colissimo_home",
        "colissimo_pickup",
        "mondial_relay_home",
        "mondial_relay_pickup",
    }
    for tariff in body:
        assert tariff["carrier"]
        assert tariff["name"]
        assert tariff["delivery_mode"] in {"home", "pickup"}
        assert tariff["versions"]
        for version in tariff["versions"]:
            assert isinstance(version["zones"], dict)
            for value in _money_fields(version):
                assert isinstance(value, str)
            for surcharge in version["surcharges"]:
                for key in ("amount", "percent"):
                    if surcharge[key] is not None:
                        assert isinstance(surcharge[key], str)
            rule = version["weight_rule"]
            if rule["type"] == "bands":
                assert rule["bands"]
                for band in rule["bands"]:
                    assert isinstance(band["max_kg"], str)
                    assert isinstance(band["price"], str)
            else:
                assert rule["type"] == "first_additional"
                assert isinstance(rule["first_kg"], str)
                assert isinstance(rule["step_price"], str)


def test_maps_both_weight_rule_types_and_surcharges() -> None:
    body = {item["service"]: item for item in client.get("/tariffs").json()}

    bands = body["colissimo_home"]["versions"][0]
    assert bands["valid_from"] == "2026-01-01"
    assert bands["valid_to"] == "2027-01-01"
    assert bands["weight_rule"]["type"] == "bands"
    assert bands["weight_rule"]["bands"][0] == {"max_kg": "0.25", "price": "4.95"}
    assert bands["zones"]["overseas"] == "12.00"
    assert bands["transit_days"]["mainland"] == 2
    assert bands["volumetric_divisor"] is None

    first_additional = body["mondial_relay_home"]["versions"][0]
    assert first_additional["weight_rule"] == {
        "type": "first_additional",
        "bands": [],
        "first_kg": "1",
        "first_price": "6.90",
        "step_kg": "1",
        "step_price": "1.10",
    }
    assert first_additional["volumetric_divisor"] == "5000"
    assert first_additional["minimum_charge"] == "7.50"
    assert first_additional["surcharges"] == [
        {
            "code": "corsica",
            "label": "Supplément Corse",
            "amount": "6.00",
            "percent": None,
            "zones": ["corsica"],
        },
        {
            "code": "fuel",
            "label": "Surcharge carburant",
            "amount": None,
            "percent": "3.5",
            "zones": None,
        },
    ]
