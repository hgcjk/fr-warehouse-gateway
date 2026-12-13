"""Operations overview for the home page (module 5)."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.auth_deps import ensure_merchant, require_viewer
from app.config import settings
from app.core.errors import error_responses
from app.core.security import Principal
from app.db.session import get_session
from app.models import Alert, Merchant, Order, Shipment, ShipmentStatus
from app.schemas.dashboard import CarrierCount, DashboardSummary, StatusCount
from app.shipping.idempotency import active_shipment_filter

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _shipment_filters(merchant_code: str | None) -> list:
    """Restrict shipment-based aggregates to one merchant, if one is requested."""
    if merchant_code is None:
        return []
    return [
        Shipment.merchant_id.in_(
            select(Merchant.id).where(Merchant.code == merchant_code)
        )
    ]


def _today_bounds(now: datetime) -> tuple[datetime, datetime]:
    """Start and end of the current business day, converted back to UTC."""
    zone = ZoneInfo(settings.business_timezone)
    local = now.astimezone(zone)
    start = datetime.combine(local.date(), time.min, tzinfo=zone)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


@router.get(
    "/summary",
    response_model=DashboardSummary,
    responses=error_responses(401, 403, 422),
    summary="Get the operations dashboard summary",
)
def dashboard_summary(
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_viewer)],
    merchant_code: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
) -> DashboardSummary:
    # An API key never gains access by omitting merchant_code; asking for another
    # merchant is an explicit 403 (ADR 0005), same as the alert board.
    if principal.merchant_code is not None and merchant_code is not None:
        ensure_merchant(principal, merchant_code)
    effective_merchant = (
        principal.merchant_code if principal.merchant_code is not None else merchant_code
    )
    filters = _shipment_filters(effective_merchant)

    no_shipment = (
        select(Shipment.id)
        .where(
            Shipment.merchant_id == Order.merchant_id,
            Shipment.order_ref == Order.order_ref,
            active_shipment_filter(),
        )
        .exists()
    )
    pending_statement = select(func.count()).select_from(Order).where(~no_shipment)
    if effective_merchant is not None:
        pending_statement = pending_statement.where(
            Order.merchant_id.in_(
                select(Merchant.id).where(Merchant.code == effective_merchant)
            )
        )
    pending_orders = session.scalar(pending_statement) or 0

    now = datetime.now(UTC)
    start, end = _today_bounds(now)
    shipped_today = (
        session.scalar(
            select(func.count())
            .select_from(Shipment)
            .where(
                Shipment.status == ShipmentStatus.CREATED.value,
                Shipment.updated_at >= start,
                Shipment.updated_at < end,
                *filters,
            )
        )
        or 0
    )
    failed_shipments = (
        session.scalar(
            select(func.count())
            .select_from(Shipment)
            .where(
                Shipment.status == ShipmentStatus.FAILED.value,
                *filters,
            )
        )
        or 0
    )
    unknown_shipments = (
        session.scalar(
            select(func.count())
            .select_from(Shipment)
            .where(
                Shipment.status == ShipmentStatus.UNKNOWN.value,
                *filters,
            )
        )
        or 0
    )
    open_alerts = (
        session.scalar(
            select(func.count())
            .select_from(Alert)
            .join(Shipment, Alert.shipment_id == Shipment.id)
            .where(Alert.state == "open", *filters)
        )
        or 0
    )

    by_status = [
        StatusCount(status=status, count=count)
        for status, count in session.execute(
            select(Shipment.status, func.count())
            .where(*filters)
            .group_by(Shipment.status)
            .order_by(Shipment.status)
        ).all()
    ]
    by_carrier = [
        CarrierCount(carrier=carrier, count=count)
        for carrier, count in session.execute(
            select(Shipment.carrier, func.count())
            .where(Shipment.status == ShipmentStatus.CREATED.value, *filters)
            .group_by(Shipment.carrier)
            .order_by(Shipment.carrier)
        ).all()
    ]
    by_tracking_status = [
        StatusCount(status=status, count=count)
        for status, count in session.execute(
            select(Shipment.tracking_status, func.count())
            .where(Shipment.tracking_status.is_not(None), *filters)
            .group_by(Shipment.tracking_status)
            .order_by(Shipment.tracking_status)
        ).all()
    ]

    return DashboardSummary(
        pending_orders=pending_orders,
        shipped_today=shipped_today,
        failed_shipments=failed_shipments,
        unknown_shipments=unknown_shipments,
        open_alerts=open_alerts,
        by_status=by_status,
        by_carrier=by_carrier,
        by_tracking_status=by_tracking_status,
        generated_at=now,
    )
