"""渠道降级（ADR 0003）：只在同一派送方式内切换。

An extra cost within EUR 1.00 or 10 % of the failed price is switched to
automatically and recorded; anything above that is returned as alternatives so
the merchant can confirm. Permanent and unknown outcomes never reach this module.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.rating.pipeline import Quote

CENT = Decimal("0.01")

CARRIER_NAMES = {
    "colissimo": "Colissimo",
    "mondial_relay": "Mondial Relay",
    "chronopost": "Chronopost",
    "dpd": "DPD",
    "gls": "GLS",
}
DELIVERY_MODE_NAMES = {"home": "送货上门", "pickup": "自提点"}


@dataclass(frozen=True)
class FallbackPolicy:
    """How much more a fallback may cost before the merchant has to confirm it."""

    max_extra_eur: Decimal = Decimal("1.00")
    max_extra_ratio: Decimal = Decimal("0.10")


@dataclass(frozen=True)
class FallbackOption:
    """One candidate channel, priced relative to the failed channel."""

    carrier: str
    service: str
    service_name: str
    delivery_mode: str
    price_eur: Decimal
    extra_eur: Decimal


@dataclass(frozen=True)
class FallbackDecision:
    kind: Literal["switch", "confirm", "none"]
    option: FallbackOption | None
    alternatives: tuple[FallbackOption, ...]
    reason: str


def _carrier_label(code: str) -> str:
    return CARRIER_NAMES.get(code, code)


def _mode_label(mode: str) -> str:
    return DELIVERY_MODE_NAMES.get(mode, mode)


def _money(amount: Decimal) -> Decimal:
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def _signed(amount: Decimal) -> str:
    return f"{_money(amount):+.2f}"


def _option(quote: Quote, failed_price: Decimal | None) -> FallbackOption:
    extra = Decimal("0.00") if failed_price is None else quote.price - failed_price
    return FallbackOption(
        carrier=quote.carrier,
        service=quote.service,
        service_name=quote.service_name,
        delivery_mode=quote.delivery_mode,
        price_eur=_money(quote.price),
        extra_eur=_money(extra),
    )


def decide(
    *,
    failed_carrier: str,
    failed_service: str,
    failed_price: Decimal | None,
    delivery_mode: str,
    quotes: Iterable[Quote],
    excluded_carriers: set[str],
    policy: FallbackPolicy,
    error_text: str,
) -> FallbackDecision:
    """Pick the cheapest usable channel in the same delivery mode.

    ``excluded_carriers`` must contain the failed carrier and every channel whose
    label creation is disabled. The first candidate is switched to when its extra
    cost is within the absolute or relative threshold; otherwise all candidates
    are returned for the merchant to confirm.
    """
    candidates = sorted(
        (
            quote
            for quote in quotes
            if quote.delivery_mode == delivery_mode and quote.carrier not in excluded_carriers
        ),
        key=lambda quote: quote.price,
    )
    failed_label = _carrier_label(failed_carrier)
    if not candidates:
        reason = (
            f"{failed_label} 渠道（{failed_service}）暂不可用（{error_text}），"
            "没有同派送方式的备选渠道"
        )
        return FallbackDecision(kind="none", option=None, alternatives=(), reason=reason)

    options = [_option(quote, failed_price) for quote in candidates]
    first = options[0]
    mode = _mode_label(first.delivery_mode)
    new_channel = f"{_carrier_label(first.carrier)} {first.service_name}"

    if failed_price is None:
        reason = (
            f"{failed_label} 渠道（{failed_service}）暂不可用（{error_text}），"
            f"原价未知，最低备选 {new_channel}（{mode}）新价格 {first.price_eur:.2f} €"
        )
        return FallbackDecision("confirm", first, tuple(options), reason)

    extra = candidates[0].price - failed_price
    if extra <= policy.max_extra_eur or extra <= failed_price * policy.max_extra_ratio:
        reason = (
            f"{failed_label} 渠道（{failed_service}）暂不可用（{error_text}），"
            f"自动改用 {new_channel}（{mode}），差价 {_signed(extra)} €"
        )
        return FallbackDecision("switch", first, (), reason)

    reason = (
        f"{failed_label} 渠道（{failed_service}）暂不可用（{error_text}），"
        f"最低备选 {new_channel}（{mode}）新价格 {first.price_eur:.2f} €，"
        f"差价 {_signed(extra)} €"
    )
    return FallbackDecision("confirm", first, tuple(options), reason)
