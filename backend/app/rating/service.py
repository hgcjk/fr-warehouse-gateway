"""Glue between the API and the pure rating engine: tariff cache and request mapping."""

from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import settings
from app.rating.pipeline import Parcel, QuoteResult, quote_all
from app.rating.tariffs import ServiceTariff, load_tariffs
from app.rating.zones import classify_postcode
from app.schemas.quotes import QuoteRequest


@lru_cache
def _tariffs(directory: Path) -> tuple[ServiceTariff, ...]:
    return tuple(load_tariffs(directory))


def get_tariffs() -> tuple[ServiceTariff, ...]:
    return _tariffs(settings.tariffs_dir)


def today() -> date:
    return datetime.now(ZoneInfo(settings.business_timezone)).date()


def quote(request: QuoteRequest, tariffs: tuple[ServiceTariff, ...]) -> QuoteResult:
    selected = [
        t
        for t in tariffs
        if (request.carriers is None or t.carrier in request.carriers)
        and (request.delivery_mode is None or t.delivery_mode == request.delivery_mode)
    ]
    parcel = Parcel(
        weight_kg=request.weight_kg,
        length_cm=request.length_cm,
        width_cm=request.width_cm,
        height_cm=request.height_cm,
    )
    zone = classify_postcode(request.postcode, request.country)
    return quote_all(selected, parcel, zone, request.quote_date or today())
