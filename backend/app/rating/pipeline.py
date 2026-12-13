"""Fixed rating pipeline (ADR 0004).

Order, never re-arbitrated by priorities:
  1. service area (zone)      2. chargeable weight      3. weight price
  4. zone base price          5. surcharges (fixed, then percent)
  6. minimum charge           7. rounding to the cent (only here, ROUND_HALF_UP)

All amounts are Decimal end to end.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.rating.tariffs import ServiceTariff, TariffVersion
from app.rating.zones import Zone

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Parcel:
    weight_kg: Decimal
    length_cm: Decimal | None = None
    width_cm: Decimal | None = None
    height_cm: Decimal | None = None

    @property
    def volume_cm3(self) -> Decimal | None:
        if None in (self.length_cm, self.width_cm, self.height_cm):
            return None
        return self.length_cm * self.width_cm * self.height_cm

    @property
    def longest_side_cm(self) -> Decimal | None:
        sides = [s for s in (self.length_cm, self.width_cm, self.height_cm) if s is not None]
        return max(sides) if sides else None


@dataclass(frozen=True)
class BreakdownLine:
    step: str
    label: str
    amount: Decimal


@dataclass(frozen=True)
class Quote:
    carrier: str
    service: str
    service_name: str
    delivery_mode: str
    price: Decimal
    transit_days: int | None
    chargeable_weight_kg: Decimal
    tariff_valid_from: date
    breakdown: tuple[BreakdownLine, ...]


@dataclass(frozen=True)
class Unavailable:
    carrier: str
    service: str
    service_name: str
    reason_code: str
    reason: str


@dataclass(frozen=True)
class QuoteResult:
    quote_date: date
    zone: Zone
    available: list[Quote] = field(default_factory=list)
    unavailable: list[Unavailable] = field(default_factory=list)


def chargeable_weight(parcel: Parcel, divisor: Decimal | None) -> Decimal:
    """max(actual weight, volumetric weight); volumetric only if the tariff has a divisor."""
    volume = parcel.volume_cm3
    if divisor is None or volume is None:
        return parcel.weight_kg
    return max(parcel.weight_kg, volume / divisor)


def rate_service(
    tariff: ServiceTariff, parcel: Parcel, zone: Zone, on: date
) -> Quote | Unavailable:
    def unavailable(code: str, reason: str) -> Unavailable:
        return Unavailable(tariff.carrier, tariff.service, tariff.name, code, reason)

    version: TariffVersion | None = tariff.version_on(on)
    if version is None:
        return unavailable("no_tariff", f"no tariff version valid on {on.isoformat()}")

    # 1. service area
    if zone not in version.zone_base:
        return unavailable("zone_not_served", f"destination zone '{zone}' is not served")

    # 2. chargeable weight (+ size limits)
    weight = chargeable_weight(parcel, version.volumetric_divisor)
    if weight > version.max_weight_kg:
        return unavailable(
            "too_heavy", f"chargeable weight {weight} kg exceeds {version.max_weight_kg} kg"
        )
    longest = parcel.longest_side_cm
    if (
        version.max_length_cm is not None
        and longest is not None
        and longest > version.max_length_cm
    ):
        return unavailable(
            "too_long", f"longest side {longest} cm exceeds {version.max_length_cm} cm"
        )

    lines: list[BreakdownLine] = []

    # 3. weight price
    weight_price = version.weight_rule.price(weight)
    if weight_price is None:
        return unavailable("too_heavy", f"no weight band for {weight} kg")
    lines.append(BreakdownLine("weight", version.weight_rule.describe(weight), weight_price))
    subtotal = weight_price

    # 4. zone base price
    zone_base = version.zone_base[zone]
    if zone_base:
        lines.append(BreakdownLine("zone", f"zone base ({zone})", zone_base))
        subtotal += zone_base

    # 5. surcharges: fixed amounts in declared order, then percentages of that subtotal
    applicable = [s for s in version.surcharges if s.applies_to(zone)]
    for s in applicable:
        if s.amount is not None:
            lines.append(BreakdownLine("surcharge", s.label, s.amount))
            subtotal += s.amount
    percent_base = subtotal
    for s in applicable:
        if s.percent is not None:
            amount = percent_base * s.percent / Decimal(100)
            lines.append(BreakdownLine("surcharge", f"{s.label} ({s.percent}%)", amount))
            subtotal += amount

    # 6. minimum charge
    if subtotal < version.minimum_charge:
        lines.append(
            BreakdownLine("minimum", "minimum charge top-up", version.minimum_charge - subtotal)
        )
        subtotal = version.minimum_charge

    # 7. rounding, once
    price = subtotal.quantize(CENT, rounding=ROUND_HALF_UP)
    if price != subtotal:
        lines.append(BreakdownLine("rounding", "rounding to the cent", price - subtotal))

    return Quote(
        carrier=tariff.carrier,
        service=tariff.service,
        service_name=tariff.name,
        delivery_mode=tariff.delivery_mode,
        price=price,
        transit_days=version.transit_days.get(zone),
        chargeable_weight_kg=weight,
        tariff_valid_from=version.valid_from,
        breakdown=tuple(lines),
    )


def quote_all(
    tariffs: Iterable[ServiceTariff], parcel: Parcel, zone: Zone, on: date
) -> QuoteResult:
    """Rate every service; available ones sorted by price, then transit, then service code."""
    result = QuoteResult(quote_date=on, zone=zone)
    for tariff in tariffs:
        if zone is Zone.UNSUPPORTED:
            result.unavailable.append(
                Unavailable(
                    tariff.carrier,
                    tariff.service,
                    tariff.name,
                    "unsupported_destination",
                    "destination is not supported",
                )
            )
            continue
        outcome = rate_service(tariff, parcel, zone, on)
        (result.available if isinstance(outcome, Quote) else result.unavailable).append(outcome)
    result.available.sort(
        key=lambda q: (q.price, q.transit_days if q.transit_days is not None else 99, q.service)
    )
    return result
