import json
from datetime import date
from decimal import Decimal as D

import pytest

from app.config import settings
from app.rating.rules import build_weight_rule, registered_types
from app.rating.tariffs import load_tariffs, parse_service_tariff


def raw_tariff(*versions):
    return {
        "carrier": "acme",
        "service": "acme_home",
        "delivery_mode": "home",
        "versions": list(versions),
    }


def version(valid_from, valid_to=None, price="5.00"):
    return {
        "valid_from": valid_from,
        "valid_to": valid_to,
        "weight_rule": {"type": "bands", "bands": [{"max_kg": "5", "price": price}]},
        "zones": {"mainland": "0"},
        "max_weight_kg": "5",
    }


TWO_VERSIONS = raw_tariff(
    version("2026-01-01", "2026-07-01", "5.00"), version("2026-07-01", None, "5.50")
)


@pytest.mark.parametrize(
    ("day", "price"),
    [
        (date(2026, 1, 1), "5.00"),  # valid_from inclusive
        (date(2026, 6, 30), "5.00"),
        (date(2026, 7, 1), "5.50"),  # valid_to exclusive
        (date(2030, 1, 1), "5.50"),  # open-ended
    ],
)
def test_version_selected_by_date(day, price):
    tariff = parse_service_tariff(TWO_VERSIONS)
    assert tariff.version_on(day).weight_rule.price(D("1")) == D(price)


def test_before_first_version_has_no_tariff():
    assert parse_service_tariff(TWO_VERSIONS).version_on(date(2025, 12, 31)) is None


def test_gap_between_versions_has_no_tariff():
    tariff = parse_service_tariff(
        raw_tariff(version("2026-01-01", "2026-03-01"), version("2026-04-01"))
    )
    assert tariff.version_on(date(2026, 3, 15)) is None


@pytest.mark.parametrize(
    "versions",
    [
        [version("2026-01-01", "2026-07-02"), version("2026-07-01")],  # overlap by a day
        [version("2026-01-01"), version("2026-07-01")],  # open-ended then another
        [version("2026-07-01"), version("2026-01-01", "2026-08-01")],  # unsorted input
    ],
)
def test_overlapping_versions_rejected(versions):
    with pytest.raises(ValueError, match="overlapping"):
        parse_service_tariff(raw_tariff(*versions))


def test_valid_to_must_be_after_valid_from():
    with pytest.raises(ValueError):
        parse_service_tariff(raw_tariff(version("2026-07-01", "2026-07-01")))


def test_surcharge_needs_exactly_one_of_amount_or_percent():
    bad = version("2026-01-01")
    bad["surcharges"] = [{"code": "x", "amount": "1", "percent": "2"}]
    with pytest.raises(ValueError, match="exactly one"):
        parse_service_tariff(raw_tariff(bad))


def test_unknown_weight_rule_type():
    with pytest.raises(ValueError, match="unknown weight rule"):
        build_weight_rule({"type": "volume_steps"})


def test_bands_must_increase():
    with pytest.raises(ValueError):
        build_weight_rule(
            {
                "type": "bands",
                "bands": [{"max_kg": "3", "price": "1"}, {"max_kg": "1", "price": "2"}],
            }
        )


def test_registered_rule_types():
    assert registered_types() == ["bands", "first_additional"]


def test_load_tariffs_rejects_duplicate_service(tmp_path):
    for name in ("a.json", "b.json"):
        (tmp_path / name).write_text(json.dumps(raw_tariff(version("2026-01-01"))), "utf-8")
    with pytest.raises(ValueError, match="duplicate service"):
        load_tariffs(tmp_path)


def test_load_tariffs_names_the_bad_file(tmp_path):
    (tmp_path / "broken.json").write_text(json.dumps({"carrier": "x"}), "utf-8")
    with pytest.raises(ValueError, match="broken.json"):
        load_tariffs(tmp_path)


def test_demo_fixture_tariffs_load():
    tariffs = load_tariffs(settings.tariffs_dir)
    assert {t.service for t in tariffs} == {
        "colissimo_home",
        "colissimo_pickup",
        "mondial_relay_home",
        "mondial_relay_pickup",
    }
    assert all(t.version_on(date(2026, 12, 13)) for t in tariffs)
