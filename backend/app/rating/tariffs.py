"""Tariff loading and effective-date selection (ADR 0004).

Each service has several versions; a version is valid on ``[valid_from, valid_to)``
(``valid_to`` exclusive, None = open-ended). Versions of one service must not
overlap. Quoting picks the version valid on the quote date, so a past quote can
always be reproduced.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.rating.rules import WeightRule, build_weight_rule
from app.rating.zones import Zone

DELIVERY_MODES = ("home", "pickup")


@dataclass(frozen=True)
class Surcharge:
    code: str
    label: str
    amount: Decimal | None = None  # fixed amount
    percent: Decimal | None = None  # percentage of the subtotal after fixed surcharges
    zones: frozenset[Zone] | None = None  # None = all zones

    def applies_to(self, zone: Zone) -> bool:
        return self.zones is None or zone in self.zones


@dataclass(frozen=True)
class TariffVersion:
    valid_from: date
    valid_to: date | None
    weight_rule: WeightRule
    zone_base: Mapping[Zone, Decimal]  # zone missing = service does not deliver there
    transit_days: Mapping[Zone, int]
    max_weight_kg: Decimal
    max_length_cm: Decimal | None = None
    volumetric_divisor: Decimal | None = None
    surcharges: tuple[Surcharge, ...] = ()
    minimum_charge: Decimal = Decimal("0")

    def is_valid_on(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_to is None or day < self.valid_to)


@dataclass(frozen=True)
class ServiceTariff:
    carrier: str
    service: str
    name: str
    delivery_mode: str
    versions: tuple[TariffVersion, ...]
    source: str = ""

    def version_on(self, day: date) -> TariffVersion | None:
        for version in self.versions:
            if version.is_valid_on(day):
                return version
        return None


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


def _zone_map(raw: Mapping[str, Any], cast) -> dict[Zone, Any]:
    return {Zone(k): cast(v) for k, v in raw.items()}


def _parse_surcharge(raw: Mapping[str, Any]) -> Surcharge:
    amount = raw.get("amount")
    percent = raw.get("percent")
    if (amount is None) == (percent is None):
        raise ValueError(f"surcharge {raw.get('code')!r} needs exactly one of amount / percent")
    zones = raw.get("zones")
    return Surcharge(
        code=raw["code"],
        label=raw.get("label", raw["code"]),
        amount=_dec(amount) if amount is not None else None,
        percent=_dec(percent) if percent is not None else None,
        zones=frozenset(Zone(z) for z in zones) if zones is not None else None,
    )


def _parse_version(raw: Mapping[str, Any]) -> TariffVersion:
    valid_to = raw.get("valid_to")
    version = TariffVersion(
        valid_from=date.fromisoformat(raw["valid_from"]),
        valid_to=date.fromisoformat(valid_to) if valid_to else None,
        weight_rule=build_weight_rule(raw["weight_rule"]),
        zone_base=_zone_map(raw["zones"], _dec),
        transit_days=_zone_map(raw.get("transit_days", {}), int),
        max_weight_kg=_dec(raw["max_weight_kg"]),
        max_length_cm=_dec(raw["max_length_cm"]) if raw.get("max_length_cm") else None,
        volumetric_divisor=(
            _dec(raw["volumetric_divisor"]) if raw.get("volumetric_divisor") else None
        ),
        surcharges=tuple(_parse_surcharge(s) for s in raw.get("surcharges", [])),
        minimum_charge=_dec(raw.get("minimum_charge", "0")),
    )
    if version.valid_to is not None and version.valid_to <= version.valid_from:
        raise ValueError(f"valid_to must be after valid_from ({version.valid_from})")
    return version


def check_no_overlap(versions: Iterable[TariffVersion]) -> None:
    ordered = sorted(versions, key=lambda v: v.valid_from)
    for prev, nxt in zip(ordered, ordered[1:], strict=False):
        if prev.valid_to is None or prev.valid_to > nxt.valid_from:
            raise ValueError(f"overlapping tariff versions: {prev.valid_from} and {nxt.valid_from}")


def parse_service_tariff(raw: Mapping[str, Any]) -> ServiceTariff:
    if raw["delivery_mode"] not in DELIVERY_MODES:
        raise ValueError(f"delivery_mode must be one of {DELIVERY_MODES}")
    versions = tuple(
        sorted((_parse_version(v) for v in raw["versions"]), key=lambda v: v.valid_from)
    )
    check_no_overlap(versions)
    return ServiceTariff(
        carrier=raw["carrier"],
        service=raw["service"],
        name=raw.get("name", raw["service"]),
        delivery_mode=raw["delivery_mode"],
        versions=versions,
        source=raw.get("source", ""),
    )


def load_tariffs(directory: Path) -> list[ServiceTariff]:
    """Load every ``*.json`` tariff file in ``directory`` (sorted by file name)."""
    tariffs = []
    seen: set[str] = set()
    for path in sorted(directory.glob("*.json")):
        try:
            tariff = parse_service_tariff(json.loads(path.read_text(encoding="utf-8")))
        except (KeyError, ValueError) as exc:
            raise ValueError(f"invalid tariff file {path.name}: {exc}") from exc
        if tariff.service in seen:
            raise ValueError(f"duplicate service {tariff.service!r} in {path.name}")
        seen.add(tariff.service)
        tariffs.append(tariff)
    return tariffs
