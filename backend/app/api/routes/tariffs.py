"""Read-only tariff catalogue for the admin UI."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.auth_deps import require_viewer
from app.core.errors import error_responses
from app.core.security import Principal
from app.rating.rules import BandsRule, FirstAdditionalRule, WeightRule
from app.rating.service import get_tariffs
from app.rating.tariffs import ServiceTariff, Surcharge, TariffVersion
from app.schemas.tariffs import (
    TariffOut,
    TariffSurchargeOut,
    TariffVersionOut,
    TariffWeightBandOut,
    TariffWeightRuleOut,
)

router = APIRouter(prefix="/tariffs", tags=["tariffs"])


def _decimal_text(value) -> str:
    return str(value)


def _weight_rule_out(rule: WeightRule) -> TariffWeightRuleOut:
    if isinstance(rule, BandsRule):
        return TariffWeightRuleOut(
            type="bands",
            bands=[
                TariffWeightBandOut(
                    max_kg=_decimal_text(band.max_kg),
                    price=_decimal_text(band.price),
                )
                for band in rule.bands
            ],
        )
    if isinstance(rule, FirstAdditionalRule):
        return TariffWeightRuleOut(
            type="first_additional",
            first_kg=_decimal_text(rule.first_kg),
            first_price=_decimal_text(rule.first_price),
            step_kg=_decimal_text(rule.step_kg),
            step_price=_decimal_text(rule.step_price),
        )
    raise TypeError(f"unsupported weight rule: {type(rule).__name__}")


def _surcharge_out(surcharge: Surcharge) -> TariffSurchargeOut:
    return TariffSurchargeOut(
        code=surcharge.code,
        label=surcharge.label,
        amount=(
            _decimal_text(surcharge.amount) if surcharge.amount is not None else None
        ),
        percent=(
            _decimal_text(surcharge.percent) if surcharge.percent is not None else None
        ),
        zones=(
            [zone.value for zone in sorted(surcharge.zones, key=lambda zone: zone.value)]
            if surcharge.zones is not None
            else None
        ),
    )


def _version_out(version: TariffVersion) -> TariffVersionOut:
    return TariffVersionOut(
        valid_from=version.valid_from,
        valid_to=version.valid_to,
        weight_rule=_weight_rule_out(version.weight_rule),
        zones={
            zone.value: _decimal_text(price)
            for zone, price in version.zone_base.items()
        },
        transit_days={
            zone.value: days for zone, days in version.transit_days.items()
        },
        max_weight_kg=_decimal_text(version.max_weight_kg),
        max_length_cm=(
            _decimal_text(version.max_length_cm)
            if version.max_length_cm is not None
            else None
        ),
        volumetric_divisor=(
            _decimal_text(version.volumetric_divisor)
            if version.volumetric_divisor is not None
            else None
        ),
        minimum_charge=_decimal_text(version.minimum_charge),
        surcharges=[_surcharge_out(item) for item in version.surcharges],
    )


def _tariff_out(tariff: ServiceTariff) -> TariffOut:
    return TariffOut(
        carrier=tariff.carrier,
        service=tariff.service,
        name=tariff.name,
        delivery_mode=tariff.delivery_mode,
        source=tariff.source,
        versions=[_version_out(version) for version in tariff.versions],
    )


@router.get(
    "",
    response_model=list[TariffOut],
    responses=error_responses(401, 403),
    summary="List the loaded tariffs with all versions",
)
def list_tariffs(
    principal: Annotated[Principal, Depends(require_viewer)],
) -> list[TariffOut]:
    return [_tariff_out(tariff) for tariff in get_tariffs()]
