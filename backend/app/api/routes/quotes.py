"""POST /quotes: compare carriers for one parcel (module 1)."""

from dataclasses import asdict

from fastapi import APIRouter, Depends

from app.rating.service import get_tariffs, quote
from app.rating.tariffs import ServiceTariff
from app.schemas.quotes import QuoteOut, QuoteRequest, QuoteResponse, UnavailableOut

router = APIRouter(tags=["quotes"])


@router.post("/quotes", response_model=QuoteResponse, summary="Compare carriers for a parcel")
def create_quote(
    body: QuoteRequest, tariffs: tuple[ServiceTariff, ...] = Depends(get_tariffs)
) -> QuoteResponse:
    result = quote(body, tariffs)
    return QuoteResponse(
        quote_date=result.quote_date,
        zone=result.zone.value,
        available=[
            QuoteOut(
                carrier=q.carrier,
                service=q.service,
                service_name=q.service_name,
                delivery_mode=q.delivery_mode,
                price_eur=q.price,
                transit_days=q.transit_days,
                chargeable_weight_kg=q.chargeable_weight_kg,
                tariff_valid_from=q.tariff_valid_from,
                breakdown=[asdict(line) for line in q.breakdown],
            )
            for q in result.available
        ],
        unavailable=[UnavailableOut(**asdict(u)) for u in result.unavailable],
    )
