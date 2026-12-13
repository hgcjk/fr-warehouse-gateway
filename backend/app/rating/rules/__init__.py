"""Weight-price rule plugins (pipeline step 3).

A tariff names its rule with ``weight_rule.type``. Adding a carrier that uses an
existing type is configuration only; a new pricing style means one new class
registered here, and the pipeline itself does not change.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol


class WeightRule(Protocol):
    def price(self, chargeable_kg: Decimal) -> Decimal | None:
        """Price for this weight, or None when the weight is out of range."""

    def describe(self, chargeable_kg: Decimal) -> str:
        """Human-readable label for the price breakdown."""


_REGISTRY: dict[str, Callable[[Mapping[str, Any]], WeightRule]] = {}


def register(rule_type: str):
    def deco(factory):
        if rule_type in _REGISTRY:
            raise ValueError(f"weight rule type already registered: {rule_type}")
        _REGISTRY[rule_type] = factory.from_config
        return factory

    return deco


def build_weight_rule(config: Mapping[str, Any]) -> WeightRule:
    rule_type = config.get("type")
    try:
        factory = _REGISTRY[rule_type]
    except KeyError:
        raise ValueError(f"unknown weight rule type: {rule_type!r}") from None
    return factory(config)


def registered_types() -> list[str]:
    return sorted(_REGISTRY)


@dataclass(frozen=True)
class Band:
    max_kg: Decimal
    price: Decimal


@register("bands")
@dataclass(frozen=True)
class BandsRule:
    """Weight bands, upper bound inclusive ("jusqu'à 3 kg" means <= 3.000 kg)."""

    bands: tuple[Band, ...]

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> BandsRule:
        bands = tuple(
            Band(Decimal(str(b["max_kg"])), Decimal(str(b["price"]))) for b in config["bands"]
        )
        if not bands:
            raise ValueError("bands rule needs at least one band")
        limits = [b.max_kg for b in bands]
        if limits != sorted(limits) or len(set(limits)) != len(limits):
            raise ValueError("band limits must be strictly increasing")
        return cls(bands)

    def _band(self, kg: Decimal) -> Band | None:
        for band in self.bands:
            if kg <= band.max_kg:
                return band
        return None

    def price(self, chargeable_kg: Decimal) -> Decimal | None:
        band = self._band(chargeable_kg)
        return band.price if band else None

    def describe(self, chargeable_kg: Decimal) -> str:
        band = self._band(chargeable_kg)
        return f"weight band <= {band.max_kg} kg" if band else "out of weight bands"


@register("first_additional")
@dataclass(frozen=True)
class FirstAdditionalRule:
    """First weight at a flat price, then each started step at step_price."""

    first_kg: Decimal
    first_price: Decimal
    step_kg: Decimal
    step_price: Decimal

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> FirstAdditionalRule:
        rule = cls(
            first_kg=Decimal(str(config["first_kg"])),
            first_price=Decimal(str(config["first_price"])),
            step_kg=Decimal(str(config["step_kg"])),
            step_price=Decimal(str(config["step_price"])),
        )
        if rule.first_kg <= 0 or rule.step_kg <= 0:
            raise ValueError("first_kg and step_kg must be positive")
        return rule

    def steps(self, chargeable_kg: Decimal) -> int:
        if chargeable_kg <= self.first_kg:
            return 0
        return math.ceil((chargeable_kg - self.first_kg) / self.step_kg)

    def price(self, chargeable_kg: Decimal) -> Decimal | None:
        return self.first_price + self.step_price * self.steps(chargeable_kg)

    def describe(self, chargeable_kg: Decimal) -> str:
        n = self.steps(chargeable_kg)
        return f"first {self.first_kg} kg + {n} x {self.step_kg} kg"
