"""Alert board: list exceptions and resolve them (module 4)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.auth_deps import (
    ensure_merchant,
    ensure_shipment_access,
    require_operator,
    require_viewer,
)
from app.core.errors import error_responses
from app.core.security import Principal
from app.db.session import get_session
from app.models import Alert, Merchant, Shipment
from app.schemas.tracking import AlertOut, AlertPage
from app.tracking.alerts import MANUAL_CLOSE_PREFIX
from app.tracking.rules import AlertType

router = APIRouter(prefix="/alerts", tags=["alerts"])

AlertState = Literal["open", "resolved"]


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _alert_out(alert: Alert, shipment: Shipment) -> AlertOut:
    return AlertOut(
        id=alert.id,
        shipment_id=alert.shipment_id,
        order_ref=shipment.order_ref,
        carrier=shipment.carrier,
        tracking_number=shipment.tracking_number,
        alert_type=AlertType(alert.alert_type),
        state=alert.state,
        detail=alert.detail,
        opened_at=alert.opened_at,
        resolved_at=alert.resolved_at,
    )


def _alert_or_404(session: Session, alert_id: int) -> Alert:
    alert = session.get(Alert, alert_id)
    if alert is None:
        raise _error(404, "alert_not_found", f"告警不存在：{alert_id}")
    return alert


@router.get(
    "",
    response_model=AlertPage,
    responses=error_responses(401, 403, 422),
    summary="List alerts",
)
def list_alerts(
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_viewer)],
    state: Annotated[AlertState | None, Query()] = None,
    alert_type: Annotated[str | None, Query()] = None,
    shipment_id: Annotated[int | None, Query()] = None,
    merchant_code: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AlertPage:
    # An API key never gains access by omitting merchant_code; asking for another
    # merchant is an explicit 403 (ADR 0005).
    if principal.merchant_code is not None and merchant_code is not None:
        ensure_merchant(principal, merchant_code)
    effective_merchant = (
        principal.merchant_code if principal.merchant_code is not None else merchant_code
    )

    conditions = []
    if state is not None:
        conditions.append(Alert.state == state)
    if alert_type:
        try:
            conditions.append(Alert.alert_type == AlertType(alert_type).value)
        except ValueError as exc:
            raise _error(422, "invalid_alert_type", f"未知告警类型：{alert_type}") from exc
    if shipment_id is not None:
        conditions.append(Alert.shipment_id == shipment_id)
    if effective_merchant is not None:
        conditions.append(
            Shipment.merchant_id.in_(
                select(Merchant.id).where(Merchant.code == effective_merchant)
            )
        )

    total = (
        session.scalar(
            select(func.count())
            .select_from(Alert)
            .join(Shipment, Alert.shipment_id == Shipment.id)
            .where(*conditions)
        )
        or 0
    )
    rows = session.execute(
        select(Alert, Shipment)
        .join(Shipment, Alert.shipment_id == Shipment.id)
        .where(*conditions)
        .order_by(Alert.opened_at.desc(), Alert.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return AlertPage(
        items=[_alert_out(alert, shipment) for alert, shipment in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/{alert_id}/resolve",
    response_model=AlertOut,
    responses=error_responses(401, 403, 404),
    summary="Resolve an alert by hand",
)
def resolve_alert(
    alert_id: int,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_operator)],
) -> AlertOut:
    alert = _alert_or_404(session, alert_id)
    # Another merchant's alert is hidden as alert_not_found, never a 403: a 403
    # would confirm that the alert exists.
    try:
        shipment = ensure_shipment_access(session, principal, alert.shipment_id)
    except HTTPException as exc:
        if exc.status_code == 404:
            raise _error(404, "alert_not_found", f"告警不存在：{alert_id}") from None
        raise
    if alert.state == "open":
        alert.state = "resolved"
        alert.resolved_at = datetime.now(UTC)
        if not alert.detail.startswith(MANUAL_CLOSE_PREFIX):
            alert.detail = MANUAL_CLOSE_PREFIX + alert.detail
        session.commit()
        session.refresh(alert)
    return _alert_out(alert, shipment)
