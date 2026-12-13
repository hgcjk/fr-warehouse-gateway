"""Table-driven tests for the fixed rating pipeline (ADR 0004).

The tariffs here are built in the test so the expected prices do not move when
the demo fixtures change.
"""

from datetime import date
from decimal import Decimal as D

import pytest

from app.rating.pipeline import (
    Parcel,
    Quote,
    Unavailable,
    chargeable_weight,
    quote_all,
    rate_service,
)
from app.rating.tariffs import parse_service_tariff
from app.rating.zones import Zone

DAY = date(2026, 12, 13)

BANDS = {
    "type": "bands",
    "bands": [
        {"max_kg": "1", "price": "5.00"},
        {"max_kg": "3", "price": "8.00"},
        {"max_kg": "5", "price": "11.00"},
    ],
}


def make_tariff(**overrides):
    version = {
        "valid_from": "2026-01-01",
        "valid_to": None,
        "weight_rule": BANDS,
        "zones": {"mainland": "0", "corsica": "0"},
        "transit_days": {"mainland": 2, "corsica": 4},
        "max_weight_kg": "5",
        "max_length_cm": "100",
        "volumetric_divisor": "5000",
        "surcharges": [
            {"code": "corsica", "label": "Corsica", "amount": "3.00", "zones": ["corsica"]}
        ],
        "minimum_charge": "0",
    }
    version.update(overrides)
    return parse_service_tariff(
        {
            "carrier": "acme",
            "service": "acme_home",
            "name": "Acme Home",
            "delivery_mode": "home",
            "versions": [version],
        }
    )


def rate(weight, zone=Zone.MAINLAND, dims=(None, None, None), **overrides):
    parcel = Parcel(D(weight), *(D(x) if x is not None else None for x in dims))
    return rate_service(make_tariff(**overrides), parcel, zone, DAY)


# --- weight band boundaries: upper bound inclusive -------------------------------------


@pytest.mark.parametrize(
    ("weight", "price"),
    [
        ("0.001", "5.00"),
        ("0.999", "5.00"),
        ("1.000", "5.00"),
        ("1.001", "8.00"),
        ("2.999", "8.00"),
        ("3.000", "8.00"),
        ("3.001", "11.00"),
        ("4.999", "11.00"),
        ("5.000", "11.00"),
    ],
)
def test_weight_band_boundaries(weight, price):
    result = rate(weight)
    assert isinstance(result, Quote)
    assert result.price == D(price)


def test_over_max_weight_is_unavailable():
    result = rate("5.001")
    assert isinstance(result, Unavailable)
    assert result.reason_code == "too_heavy"


def test_band_rule_without_matching_band_is_unavailable():
    # max weight above the last band: the weight rule itself refuses
    result = rate("5.5", max_weight_kg="10")
    assert isinstance(result, Unavailable)
    assert result.reason_code == "too_heavy"


# --- volumetric weight ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("weight", "dims", "chargeable"),
    [
        ("1", ("50", "40", "7.5"), D("3")),  # 15000/5000 = 3.000 exactly
        ("1", ("50", "40", "7.4"), D("2.96")),  # just under 3
        ("4", ("50", "40", "7.5"), D("4")),  # actual weight wins
        ("1", (None, None, None), D("1")),  # no dimensions -> actual weight
        ("1", ("50", None, "10"), D("1")),  # partial dimensions -> actual weight
    ],
)
def test_chargeable_weight(weight, dims, chargeable):
    parcel = Parcel(D(weight), *(D(x) if x is not None else None for x in dims))
    assert chargeable_weight(parcel, D("5000")) == chargeable


def test_chargeable_weight_without_divisor_ignores_volume():
    parcel = Parcel(D("1"), D("100"), D("100"), D("100"))
    assert chargeable_weight(parcel, None) == D("1")


@pytest.mark.parametrize(
    ("dims", "price"),
    [
        (("50", "40", "7.5"), "8.00"),  # volumetric 3.000 -> band <= 3
        (("50", "40", "7.6"), "11.00"),  # volumetric 3.04 -> next band
        (("10", "10", "10"), "5.00"),  # small box, actual 1 kg
    ],
)
def test_volumetric_weight_moves_band(dims, price):
    assert rate("1", dims=dims).price == D(price)


def test_volumetric_weight_can_exceed_max():
    result = rate("1", dims=("99", "99", "99"))
    assert isinstance(result, Unavailable)
    assert result.reason_code == "too_heavy"


def test_too_long_is_unavailable():
    result = rate("1", dims=("101", "10", "10"))
    assert isinstance(result, Unavailable)
    assert result.reason_code == "too_long"


# --- zones ------------------------------------------------------------------------------


def test_corsica_surcharge_is_added():
    result = rate("2", zone=Zone.CORSICA)
    assert result.price == D("11.00")
    assert [(line.step, line.amount) for line in result.breakdown] == [
        ("weight", D("8.00")),
        ("surcharge", D("3.00")),
    ]
    assert result.transit_days == 4


def test_corsica_surcharge_not_applied_on_mainland():
    result = rate("2")
    assert result.price == D("8.00")
    assert all(line.step != "surcharge" for line in result.breakdown)


def test_overseas_not_served_is_unavailable_not_surcharged():
    result = rate("2", zone=Zone.OVERSEAS)
    assert isinstance(result, Unavailable)
    assert result.reason_code == "zone_not_served"


def test_overseas_served_uses_zone_base_price():
    result = rate("2", zone=Zone.OVERSEAS, zones={"mainland": "0", "overseas": "12.50"})
    assert result.price == D("20.50")
    assert ("zone", D("12.50")) in [(line.step, line.amount) for line in result.breakdown]


# --- pipeline order: fixed surcharges, then percent, then minimum, then rounding ---------


def test_percent_surcharge_applies_after_fixed_surcharges():
    result = rate(
        "2",
        zone=Zone.CORSICA,
        surcharges=[
            {"code": "fuel", "label": "Fuel", "percent": "10"},  # declared first on purpose
            {"code": "corsica", "label": "Corsica", "amount": "3.00", "zones": ["corsica"]},
        ],
    )
    # (8.00 + 3.00) * 10% = 1.10 -> 12.10
    assert result.price == D("12.10")


def test_percent_surcharges_do_not_compound():
    result = rate(
        "2",
        surcharges=[
            {"code": "fuel", "label": "Fuel", "percent": "10"},
            {"code": "peak", "label": "Peak", "percent": "10"},
        ],
    )
    assert result.price == D("9.60")  # 8 + 0.8 + 0.8, not 8 * 1.1 * 1.1 = 9.68


def test_minimum_charge_tops_up():
    result = rate("0.5", minimum_charge="6.50")
    assert result.price == D("6.50")
    assert result.breakdown[-1].step == "minimum"


def test_minimum_charge_not_applied_when_above():
    assert rate("2", minimum_charge="6.50").price == D("8.00")


def test_minimum_is_checked_after_surcharges():
    result = rate("0.5", zone=Zone.CORSICA, minimum_charge="7.00")
    assert result.price == D("8.00")  # 5 + 3 already above minimum


@pytest.mark.parametrize(
    ("percent", "price"),
    [
        ("3.5", "8.28"),  # 8 * 1.035 = 8.28 exactly
        ("3.44", "8.28"),  # 8.2752 -> 8.28
        ("3.4375", "8.28"),  # 8.275 -> half up -> 8.28
        ("3.43", "8.27"),  # 8.2744 -> 8.27
    ],
)
def test_rounding_half_up_only_at_end(percent, price):
    result = rate("2", surcharges=[{"code": "fuel", "label": "Fuel", "percent": percent}])
    assert result.price == D(price)
    assert result.price.as_tuple().exponent == -2


def test_no_intermediate_rounding():
    # two 0.004 surcharges: rounding each would give 8.00, rounding once gives 8.01
    result = rate(
        "2",
        surcharges=[
            {"code": "a", "label": "A", "amount": "0.004"},
            {"code": "b", "label": "B", "amount": "0.004"},
        ],
    )
    assert result.price == D("8.01")


def test_breakdown_sums_to_price():
    result = rate(
        "2.3",
        zone=Zone.CORSICA,
        surcharges=[
            {"code": "corsica", "label": "Corsica", "amount": "3.00", "zones": ["corsica"]},
            {"code": "fuel", "label": "Fuel", "percent": "3.5"},
        ],
    )
    assert sum(line.amount for line in result.breakdown) == result.price


# --- first weight + additional steps ------------------------------------------------------

FIRST_ADDITIONAL = {
    "type": "first_additional",
    "first_kg": "1",
    "first_price": "6.00",
    "step_kg": "0.5",
    "step_price": "1.00",
}


@pytest.mark.parametrize(
    ("weight", "price"),
    [
        ("0.2", "6.00"),
        ("1.000", "6.00"),
        ("1.001", "7.00"),
        ("1.500", "7.00"),
        ("1.501", "8.00"),
        ("2.999", "10.00"),
        ("3.000", "10.00"),
        ("3.001", "11.00"),
    ],
)
def test_first_additional_steps(weight, price):
    assert rate(weight, weight_rule=FIRST_ADDITIONAL).price == D(price)


# --- tariff validity ----------------------------------------------------------------------


def test_no_valid_version_is_unavailable():
    tariff = make_tariff(valid_from="2027-01-01")
    result = rate_service(tariff, Parcel(D("1")), Zone.MAINLAND, DAY)
    assert isinstance(result, Unavailable)
    assert result.reason_code == "no_tariff"


# --- quote_all ----------------------------------------------------------------------------


def _service(code, price, mode="home", transit=2):
    return parse_service_tariff(
        {
            "carrier": code.split("_")[0],
            "service": code,
            "delivery_mode": mode,
            "versions": [
                {
                    "valid_from": "2026-01-01",
                    "weight_rule": {"type": "bands", "bands": [{"max_kg": "5", "price": price}]},
                    "zones": {"mainland": "0"},
                    "transit_days": {"mainland": transit},
                    "max_weight_kg": "5",
                }
            ],
        }
    )


def test_quote_all_sorts_by_price_then_transit_then_code():
    tariffs = [
        _service("c_slow", "7.00", transit=5),
        _service("b_fast", "7.00", transit=1),
        _service("a_cheap", "6.00"),
        _service("d_same", "7.00", transit=1),
    ]
    result = quote_all(tariffs, Parcel(D("1")), Zone.MAINLAND, DAY)
    assert [q.service for q in result.available] == ["a_cheap", "b_fast", "d_same", "c_slow"]


def test_quote_all_no_available_service():
    result = quote_all([_service("a_x", "6.00")], Parcel(D("9")), Zone.MAINLAND, DAY)
    assert result.available == []
    assert [u.reason_code for u in result.unavailable] == ["too_heavy"]


def test_quote_all_unsupported_destination():
    result = quote_all([_service("a_x", "6.00")], Parcel(D("1")), Zone.UNSUPPORTED, DAY)
    assert result.available == []
    assert result.unavailable[0].reason_code == "unsupported_destination"
