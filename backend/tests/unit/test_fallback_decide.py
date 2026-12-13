"""Fallback rules (ADR 0003): same delivery mode, absolute/relative thresholds, ordering."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.carriers.fallback import FallbackPolicy, decide
from app.rating.pipeline import Quote

FAILED_CARRIER = "primary"
FAILED_SERVICE = "primary_home"
HOME = "home"
PICKUP = "pickup"
QUOTE_DATE = date(2026, 1, 1)


def quote(
    carrier: str,
    service: str,
    price: str,
    *,
    delivery_mode: str = HOME,
    service_name: str | None = None,
) -> Quote:
    return Quote(
        carrier=carrier,
        service=service,
        service_name=service_name or service,
        delivery_mode=delivery_mode,
        price=Decimal(price),
        transit_days=2,
        chargeable_weight_kg=Decimal("2.3"),
        tariff_valid_from=QUOTE_DATE,
        breakdown=(),
    )


def run(
    quotes: list[Quote],
    *,
    failed_price: str | None = "12.00",
    excluded: set[str] | None = None,
    delivery_mode: str = HOME,
    policy: FallbackPolicy | None = None,
):
    return decide(
        failed_carrier=FAILED_CARRIER,
        failed_service=FAILED_SERVICE,
        failed_price=None if failed_price is None else Decimal(failed_price),
        delivery_mode=delivery_mode,
        quotes=quotes,
        excluded_carriers={FAILED_CARRIER} if excluded is None else excluded,
        policy=policy or FallbackPolicy(),
        error_text="HTTP 500",
    )


@pytest.mark.parametrize(
    ("candidate_price", "expected_kind"),
    [
        ("5.99", "switch"),  # extra 0.99
        ("6.00", "switch"),  # extra 1.00, absolute boundary
        ("6.01", "confirm"),  # extra 1.01, above the absolute threshold
    ],
)
def test_absolute_threshold(candidate_price: str, expected_kind: str):
    # The 10 % rule is only 0.50 here, so these cases exercise the absolute rule.
    decision = run(
        [quote("backup", "backup_home", candidate_price)],
        failed_price="5.00",
    )

    assert decision.kind == expected_kind
    assert decision.option is not None
    assert decision.option.extra_eur == Decimal(candidate_price) - Decimal("5.00")


@pytest.mark.parametrize(
    ("candidate_price", "expected_kind"),
    [
        ("22.00", "switch"),  # extra 2.00 == 10 % of 20.00
        ("22.01", "confirm"),  # extra 2.01 > 10 %
    ],
)
def test_relative_threshold(candidate_price: str, expected_kind: str):
    decision = run(
        [quote("backup", "backup_home", candidate_price)],
        failed_price="20.00",
    )

    assert decision.kind == expected_kind


def test_cheaper_candidate_switches_and_has_negative_extra():
    decision = run([quote("backup", "backup_home", "11.00")])

    assert decision.kind == "switch"
    assert decision.option is not None
    assert decision.option.extra_eur == Decimal("-1.00")
    assert decision.alternatives == ()


def test_quotes_with_another_delivery_mode_are_not_candidates():
    decision = run([quote("backup", "backup_pickup", "12.10", delivery_mode=PICKUP)])

    assert decision.kind == "none"
    assert decision.option is None
    assert decision.alternatives == ()


def test_excluded_carriers_are_not_candidates():
    decision = run(
        [quote("backup", "backup_home", "12.10")],
        excluded={FAILED_CARRIER, "backup"},
    )

    assert decision.kind == "none"


def test_unknown_failed_price_always_asks_for_confirmation():
    decision = run(
        [
            quote("backup", "backup_home", "12.10"),
            quote("other", "other_home", "12.20"),
        ],
        failed_price=None,
    )

    assert decision.kind == "confirm"
    assert decision.option is not None
    assert decision.option.carrier == "backup"
    assert len(decision.alternatives) == 2


def test_no_candidate_returns_none():
    decision = run([])

    assert decision.kind == "none"
    assert decision.option is None
    assert decision.alternatives == ()
    assert "没有同派送方式的备选渠道" in decision.reason


def test_alternatives_are_sorted_by_price_and_keep_the_cheapest_as_option():
    decision = run(
        [
            quote("expensive", "expensive_home", "14.00"),
            quote("cheap", "cheap_home", "12.50"),
            quote("middle", "middle_home", "13.50"),
        ],
        failed_price="10.00",
    )

    assert decision.kind == "confirm"
    assert decision.option is not None
    assert decision.option.carrier == "cheap"
    assert [option.price_eur for option in decision.alternatives] == [
        Decimal("12.50"),
        Decimal("13.50"),
        Decimal("14.00"),
    ]


def test_switch_reason_mentions_the_new_channel_and_the_extra_cost():
    decision = run(
        [quote("backup", "backup_home", "12.40", service_name="Backup Home")],
        failed_price="12.00",
    )

    assert decision.kind == "switch"
    assert "自动改用" in decision.reason
    assert "Backup Home" in decision.reason
    assert "+0.40" in decision.reason
