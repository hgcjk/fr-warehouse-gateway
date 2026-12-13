"""Parcel tracking timeline and manual refresh."""

import math
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth_deps import ensure_shipment_access, require_operator, require_viewer
from app.api.deps import get_tracking_poller
from app.carriers.errors import CarrierError, RateLimitedError
from app.core.errors import error_responses
from app.core.security import Principal
from app.db.session import get_session
from app.models import Shipment, ShipmentStatus, TrackingEvent
from app.schemas.tracking import TrackingEventOut, TrackingOut
from app.tracking.poller import TrackingPoller

router = APIRouter(prefix="/shipments", tags=["tracking"])

# A repeated manual refresh inside this window answers from the stored timeline.
REFRESH_COOLDOWN = timedelta(seconds=30)


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _tracking_out(session: Session, shipment: Shipment) -> TrackingOut:
    events = session.scalars(
        select(TrackingEvent)
        .where(TrackingEvent.shipment_id == shipment.id)
        .order_by(TrackingEvent.occurred_at.desc(), TrackingEvent.id.desc())
    ).all()
    return TrackingOut(
        shipment_id=shipment.id,
        tracking_number=shipment.tracking_number,
        tracking_status=shipment.tracking_status,
        last_polled_at=shipment.last_polled_at,
        events=[
            TrackingEventOut(
                occurred_at=event.occurred_at,
                code=event.carrier_code,
                status=event.status,
                label=event.label,
            )
            for event in events
        ],
    )


@router.get(
    "/{shipment_id}/tracking",
    response_model=TrackingOut,
    responses=error_responses(401, 403, 404),
    summary="Get the tracking timeline of a shipment",
)
def get_tracking(
    shipment_id: int,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_viewer)],
) -> TrackingOut:
    shipment = ensure_shipment_access(session, principal, shipment_id)
    return _tracking_out(session, shipment)


@router.post(
    "/{shipment_id}/tracking/refresh",
    response_model=TrackingOut,
    responses=error_responses(401, 403, 404, 409, 429, 502),
    summary="Refresh the tracking timeline of a shipment",
)
def refresh_tracking(
    shipment_id: int,
    session: Annotated[Session, Depends(get_session)],
    poller: Annotated[TrackingPoller, Depends(get_tracking_poller)],
    principal: Annotated[Principal, Depends(require_operator)],
) -> TrackingOut:
    shipment = ensure_shipment_access(session, principal, shipment_id)
    if shipment.status != ShipmentStatus.CREATED.value or not shipment.tracking_number:
        raise _error(
            409,
            "not_trackable",
            "只有已出单且有跟踪号的运单可以刷新轨迹",
        )

    now = poller.clock()
    last_polled_at = shipment.last_polled_at
    if last_polled_at is not None:
        elapsed = _as_utc(now) - _as_utc(last_polled_at)
        if elapsed < REFRESH_COOLDOWN:
            return _tracking_out(session, shipment)

    try:
        poller.poll_one(shipment_id, now)
    except RateLimitedError as exc:
        retry_after = max(1, math.ceil(exc.retry_after or 1.0))
        raise HTTPException(
            status_code=429,
            detail={
                "code": "rate_limited",
                "message": "轨迹查询过于频繁，请稍后重试",
            },
            headers={"Retry-After": str(retry_after)},
        ) from exc
    except CarrierError as exc:
        raise _error(502, "carrier_error", f"渠道轨迹查询失败：{exc.message}") from exc

    session.refresh(shipment)
    return _tracking_out(session, shipment)
