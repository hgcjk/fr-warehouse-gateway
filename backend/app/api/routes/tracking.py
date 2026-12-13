"""Parcel tracking timeline."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth_deps import ensure_shipment_access, require_viewer
from app.core.errors import error_responses
from app.core.security import Principal
from app.db.session import get_session
from app.models import TrackingEvent
from app.schemas.tracking import TrackingEventOut, TrackingOut

router = APIRouter(prefix="/shipments", tags=["tracking"])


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
    events = session.scalars(
        select(TrackingEvent)
        .where(TrackingEvent.shipment_id == shipment_id)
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
