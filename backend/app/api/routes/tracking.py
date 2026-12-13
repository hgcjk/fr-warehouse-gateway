"""Parcel tracking timeline."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth_deps import require_viewer
from app.core.errors import error_responses
from app.db.session import get_session
from app.models import Shipment, TrackingEvent
from app.schemas.tracking import TrackingEventOut, TrackingOut

router = APIRouter(prefix="/shipments", tags=["tracking"])


def _shipment_or_404(session: Session, shipment_id: int) -> Shipment:
    shipment = session.get(Shipment, shipment_id)
    if shipment is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "shipment_not_found",
                "message": f"出单记录不存在：{shipment_id}",
            },
        )
    return shipment


@router.get(
    "/{shipment_id}/tracking",
    response_model=TrackingOut,
    responses=error_responses(401, 403, 404),
    dependencies=[Depends(require_viewer)],
    summary="Get the tracking timeline of a shipment",
)
def get_tracking(
    shipment_id: int,
    session: Annotated[Session, Depends(get_session)],
) -> TrackingOut:
    shipment = _shipment_or_404(session, shipment_id)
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
