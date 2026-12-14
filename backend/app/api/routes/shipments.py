"""出单接口与 PDF 面单下载（ADR 0002 / 0003）。"""

from __future__ import annotations

import csv
import io
import logging
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.auth_deps import (
    ensure_merchant,
    ensure_shipment_access,
    require_operator,
    require_viewer,
)
from app.api.deps import get_shipping_service
from app.carriers.base import Address
from app.carriers.errors import CarrierError
from app.config import settings
from app.core.errors import error_responses
from app.core.security import Principal
from app.db.session import get_session
from app.labels.pdf import render_label, render_labels
from app.models.merchant import Merchant
from app.models.order import Order
from app.models.shipment import Shipment, ShipmentStatus
from app.rating.pipeline import Parcel, Quote, quote_all
from app.rating.service import get_tariffs, today
from app.rating.zones import classify_postcode
from app.schemas.shipments import (
    BatchLabelsRequest,
    BatchShipmentItem,
    BatchShipmentRequest,
    BatchShipmentResult,
    BatchSummary,
    FallbackConfirm,
    FallbackOptionOut,
    ShipmentCancel,
    ShipmentCreate,
    ShipmentOut,
    ShipmentPage,
)
from app.schemas.shipments import ShipmentStatus as ShipmentStatusFilter
from app.shipping.idempotency import IdempotencyConflict, request_hash
from app.shipping.quoting import quote_for_request, sender_address
from app.shipping.service import ShipmentOutcome, ShipmentRequest, ShippingService
from app.shipping.state_machine import InvalidTransition

router = APIRouter(prefix="/shipments", tags=["shipments"])
logger = logging.getLogger(__name__)

BUSINESS_TZ = ZoneInfo(settings.business_timezone)
ExportStatus = Literal["pending", "creating", "created", "failed", "unknown"]
EXPORT_COLUMNS = (
    "created_at",
    "merchant_code",
    "order_ref",
    "reference",
    "carrier",
    "service",
    "delivery_mode",
    "status",
    "tracking_number",
    "tracking_status",
    "price_eur",
    "fallback_reason",
)
EXPORT_BATCH_SIZE = 500
BATCH_FINGERPRINT_LENGTH = 32
BATCH_PICKUP_MESSAGE = "批量出单暂不支持自提，需逐单选择自提点"
BATCH_SUMMARY_FIELDS = (
    "created",
    "existing",
    "pending",
    "needs_confirmation",
    "failed",
    "error",
)


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _merchant_or_404(session: Session, merchant_code: str) -> Merchant:
    merchant = session.scalar(select(Merchant).where(Merchant.code == merchant_code))
    if merchant is None:
        raise _error(404, "merchant_not_found", f"商户不存在：{merchant_code}")
    return merchant


def _order_or_404(session: Session, merchant_id: int, order_ref: str) -> Order:
    order = session.scalar(
        select(Order).where(Order.merchant_id == merchant_id, Order.order_ref == order_ref)
    )
    if order is None:
        raise _error(404, "order_not_found", f"订单不存在：{order_ref}")
    return order


def _shipment_or_404(session: Session, shipment_id: int) -> Shipment:
    shipment = session.get(Shipment, shipment_id)
    if shipment is None:
        raise _error(404, "shipment_not_found", f"出单记录不存在：{shipment_id}")
    return shipment


def _order_for_shipment(session: Session, shipment: Shipment) -> Order:
    """The order behind a shipment; older rows only carry merchant_id + order_ref."""
    order = (
        session.get(Order, shipment.order_id)
        if shipment.order_id is not None
        else None
    )
    if order is None:
        order = session.scalar(
            select(Order).where(
                Order.merchant_id == shipment.merchant_id,
                Order.order_ref == shipment.order_ref,
            )
        )
    if order is None:
        raise _error(404, "order_not_found", f"订单不存在：{shipment.order_ref}")
    return order


def _request_from_order(
    merchant: Merchant,
    order: Order,
    *,
    carrier: str,
    service: str,
    pickup_point_id: str | None = None,
    idempotency_key: str | None = None,
) -> ShipmentRequest:
    return ShipmentRequest(
        merchant_id=merchant.id,
        merchant_code=merchant.code,
        order_ref=order.order_ref,
        carrier=carrier,
        service=service,
        sender=sender_address(),
        recipient=Address(
            name=order.recipient_name,
            line1=order.address_line,
            postcode=order.postcode,
            city=order.city,
            country=order.country,
        ),
        parcel=Parcel(
            weight_kg=order.weight_kg,
            length_cm=order.length_cm,
            width_cm=order.width_cm,
            height_cm=order.height_cm,
        ),
        pickup_point_id=pickup_point_id,
        order_id=order.id,
        idempotency_key=idempotency_key,
    )


def _find_quote(quotes: list[Quote], carrier: str, service: str) -> Quote | None:
    return next((q for q in quotes if q.carrier == carrier and q.service == service), None)


def _unavailable_reason(request: ShipmentRequest, carrier: str, service: str) -> str:
    zone = classify_postcode(request.recipient.postcode, request.recipient.country)
    result = quote_all(get_tariffs(), request.parcel, zone, on=today())
    for option in result.unavailable:
        if option.carrier == carrier and option.service == service:
            return f"{option.reason}（{option.reason_code}）"
    return "该渠道当前没有可用报价"


def _selected_quote_or_422(request: ShipmentRequest, carrier: str, service: str) -> Quote:
    quote = _find_quote(quote_for_request(request), carrier, service)
    if quote is None:
        reason = _unavailable_reason(request, carrier, service)
        raise _error(
            422,
            "service_unavailable",
            f"渠道 {carrier}/{service} 不可用：{reason}",
        )
    return quote


def _restored_request(
    session: Session, shipment: Shipment, carrier: str, service: str
) -> ShipmentRequest:
    """Rebuild the original request from the stored order and the current quote."""
    merchant = session.get(Merchant, shipment.merchant_id)
    if merchant is None:
        raise _error(404, "merchant_not_found", f"商户不存在：{shipment.merchant_id}")
    order = _order_for_shipment(session, shipment)
    request = _request_from_order(merchant, order, carrier=carrier, service=service)
    quote = _find_quote(quote_for_request(request), carrier, service)
    if quote is None:
        return replace(request, price_eur=shipment.price_eur)
    return replace(request, price_eur=quote.price, delivery_mode=quote.delivery_mode)


def _shipment_out(
    shipment: Shipment, alternatives: tuple[FallbackOptionOut, ...] = ()
) -> ShipmentOut:
    return ShipmentOut(
        id=shipment.id,
        order_id=shipment.order_id,
        order_ref=shipment.order_ref,
        reference=shipment.reference,
        carrier=shipment.carrier,
        service=shipment.service,
        status=shipment.status,
        tracking_number=shipment.tracking_number,
        price_eur=shipment.price_eur,
        attempts=shipment.attempts,
        fallback_reason=shipment.fallback_reason,
        last_error=shipment.last_error,
        tracking_status=shipment.tracking_status,
        alternatives=list(alternatives),
        created_at=shipment.created_at,
        updated_at=shipment.updated_at,
        cancelled_at=shipment.cancelled_at,
        cancel_reason=shipment.cancel_reason,
        cancelled_by=shipment.cancelled_by,
        label_url=(
            f"/shipments/{shipment.id}/label.pdf"
            if shipment.status == ShipmentStatus.CREATED.value
            else None
        ),
    )


def _create_status(outcome: ShipmentOutcome) -> int:
    if outcome.status is ShipmentStatus.CREATED:
        return 201 if outcome.created_now else 200
    if outcome.status is ShipmentStatus.FAILED:
        return 200
    if outcome.status is ShipmentStatus.CANCELLED:
        # Old Idempotency-Key replay: the cancelled row is a settled outcome.
        return 200
    return 202


def _batch_fingerprint(body: BatchShipmentRequest, order_refs: list[str]) -> str:
    """Hash the batch body so every replay of that batch reuses the same keys."""
    digest = request_hash(
        {
            "merchant_code": body.merchant_code,
            "order_refs": order_refs,
            "mode": body.mode,
            "carrier": body.carrier,
            "service": body.service,
            "delivery_mode": body.delivery_mode,
        }
    )
    # A 128-bit prefix keeps ``batch:<hash>:<order_ref>`` inside the 128-char column.
    return digest[:BATCH_FINGERPRINT_LENGTH]


def _delivery_mode_of(carrier: str, service: str) -> str | None:
    return next(
        (
            tariff.delivery_mode
            for tariff in get_tariffs()
            if tariff.carrier == carrier and tariff.service == service
        ),
        None,
    )


def _cheapest_batch_request(
    merchant: Merchant,
    order: Order,
    *,
    delivery_mode: str,
    idempotency_key: str,
) -> ShipmentRequest:
    """Pick the cheapest available quote in the requested delivery mode."""
    request = _request_from_order(
        merchant,
        order,
        carrier="",
        service="",
        idempotency_key=idempotency_key,
    )
    candidates = [
        quote
        for quote in quote_for_request(request)
        if quote.delivery_mode == delivery_mode
    ]
    if not candidates:
        raise _error(
            422,
            "no_available_quote",
            f"订单 {order.order_ref} 没有可用的{delivery_mode}报价",
        )
    cheapest = min(candidates, key=lambda quote: quote.price)
    return replace(
        request,
        carrier=cheapest.carrier,
        service=cheapest.service,
        price_eur=cheapest.price,
        delivery_mode=cheapest.delivery_mode,
    )


def _fixed_batch_request(
    merchant: Merchant,
    order: Order,
    *,
    carrier: str,
    service: str,
    idempotency_key: str,
) -> ShipmentRequest:
    """Price the channel fixed by the caller for this order."""
    request = _request_from_order(
        merchant,
        order,
        carrier=carrier,
        service=service,
        idempotency_key=idempotency_key,
    )
    quote = _selected_quote_or_422(request, carrier, service)
    if quote.delivery_mode == "pickup":
        raise _error(422, "pickup_not_supported", BATCH_PICKUP_MESSAGE)
    return replace(request, price_eur=quote.price, delivery_mode=quote.delivery_mode)


def _batch_outcome_item(
    session: Session, order_ref: str, outcome: ShipmentOutcome
) -> BatchShipmentItem:
    if outcome.status is ShipmentStatus.CREATED:
        kind = "created" if outcome.created_now else "existing"
    elif outcome.status is ShipmentStatus.FAILED:
        kind = "needs_confirmation" if outcome.alternatives else "failed"
    elif outcome.status is ShipmentStatus.CANCELLED:
        # Replaying a batch key after a cancellation returns the cancelled row.
        kind = "existing"
    else:
        kind = "pending"
    shipment = _shipment_or_404(session, outcome.shipment_id)
    return BatchShipmentItem(
        order_ref=order_ref,
        outcome=kind,
        shipment_id=outcome.shipment_id,
        tracking_number=outcome.tracking_number,
        carrier=outcome.carrier,
        service=outcome.service,
        price_eur=shipment.price_eur,
        message=outcome.last_error or outcome.fallback_reason,
    )


def _batch_error_item(order_ref: str, message: str) -> BatchShipmentItem:
    return BatchShipmentItem(order_ref=order_ref, outcome="error", message=message)


def _http_error_message(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("code") or exc.status_code)
    return str(detail)


def _batch_summary(items: list[BatchShipmentItem]) -> BatchSummary:
    counts = dict.fromkeys(BATCH_SUMMARY_FIELDS, 0)
    for item in items:
        counts[item.outcome] += 1
    return BatchSummary(**counts)


@router.post(
    "",
    response_model=ShipmentOut,
    responses=error_responses(401, 403, 404, 409, 422),
    summary="Create a shipment and its label",
)
def create_shipment(
    body: ShipmentCreate,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    service: Annotated[ShippingService, Depends(get_shipping_service)],
    principal: Annotated[Principal, Depends(require_operator)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ShipmentOut:
    ensure_merchant(principal, body.merchant_code)
    merchant = _merchant_or_404(session, body.merchant_code)
    order = _order_or_404(session, merchant.id, body.order_ref)

    request = _request_from_order(
        merchant,
        order,
        carrier=body.carrier,
        service=body.service,
        pickup_point_id=body.pickup_point_id,
        idempotency_key=idempotency_key,
    )
    quote = _selected_quote_or_422(request, body.carrier, body.service)
    if quote.delivery_mode == "pickup" and not body.pickup_point_id:
        raise _error(
            422,
            "pickup_point_required",
            f"渠道 {body.carrier}/{body.service} 需要提供自提点",
        )
    request = replace(request, price_eur=quote.price, delivery_mode=quote.delivery_mode)

    try:
        outcome = service.create(request)
    except IdempotencyConflict as exc:
        raise _error(
            409,
            "idempotency_conflict",
            "同一订单或幂等键已用于不同的出单请求",
        ) from exc

    shipment = _shipment_or_404(session, outcome.shipment_id)
    response.status_code = _create_status(outcome)
    alternatives = tuple(FallbackOptionOut(**asdict(o)) for o in outcome.alternatives)
    return _shipment_out(shipment, alternatives)


@router.post(
    "/batch",
    response_model=BatchShipmentResult,
    responses=error_responses(401, 403, 404, 422),
    summary="Create shipments for several orders in one batch",
)
def create_shipments_batch(
    body: BatchShipmentRequest,
    session: Annotated[Session, Depends(get_session)],
    service: Annotated[ShippingService, Depends(get_shipping_service)],
    principal: Annotated[Principal, Depends(require_operator)],
) -> BatchShipmentResult:
    """Create each order one after another; the batch is deliberately serial.

    The carriers already throttle us with their own rate limits, so firing the
    orders concurrently would only turn the burst into 429s and retries. Serial
    calls also keep one short transaction and one idempotency key per order: a
    bad order is reported in its own item without rolling back or duplicating
    the others, and replaying the same batch returns the existing shipments.
    """
    ensure_merchant(principal, body.merchant_code)
    if body.delivery_mode == "pickup":
        raise _error(422, "pickup_not_supported", BATCH_PICKUP_MESSAGE)
    if body.mode == "fixed" and _delivery_mode_of(body.carrier, body.service) == "pickup":
        raise _error(422, "pickup_not_supported", BATCH_PICKUP_MESSAGE)

    merchant = _merchant_or_404(session, body.merchant_code)
    order_refs = list(dict.fromkeys(body.order_refs))
    fingerprint = _batch_fingerprint(body, order_refs)
    items: list[BatchShipmentItem] = []
    for order_ref in order_refs:
        idempotency_key = f"batch:{fingerprint}:{order_ref}"
        try:
            order = _order_or_404(session, merchant.id, order_ref)
            if body.mode == "cheapest":
                request = _cheapest_batch_request(
                    merchant,
                    order,
                    delivery_mode=body.delivery_mode or "home",
                    idempotency_key=idempotency_key,
                )
            else:
                request = _fixed_batch_request(
                    merchant,
                    order,
                    carrier=body.carrier,
                    service=body.service,
                    idempotency_key=idempotency_key,
                )
            outcome = service.create(request)
            items.append(_batch_outcome_item(session, order_ref, outcome))
        except IdempotencyConflict:
            items.append(
                _batch_error_item(order_ref, "同一订单已存在不同的出单请求，无法重放")
            )
        except HTTPException as exc:
            items.append(_batch_error_item(order_ref, _http_error_message(exc)))
        except Exception:
            logger.exception("Batch shipment failed for order %s", order_ref)
            items.append(_batch_error_item(order_ref, "出单失败"))
    return BatchShipmentResult(items=items, summary=_batch_summary(items))


@router.post(
    "/labels/batch.pdf",
    responses={
        200: {
            "description": "One printable label per page; ids that could not be printed "
            "are listed in X-Skipped-Shipments.",
            "headers": {
                "X-Skipped-Shipments": {
                    "description": "Comma-separated shipment ids that were skipped.",
                    "schema": {"type": "string"},
                }
            },
            "content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}}
            },
        },
        **error_responses(401, 403, 409, 422),
    },
    summary="Download several labels merged into one PDF",
)
def download_batch_labels(
    body: BatchLabelsRequest,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_viewer)],
) -> Response:
    """Merge one 100 x 150 mm page per printable shipment, in the given order.

    Shipments that the caller cannot access (hidden as missing) and shipments
    that are not created yet are skipped and listed in ``X-Skipped-Shipments``.
    """
    pages: list[tuple[Shipment, Order]] = []
    skipped: list[int] = []
    for shipment_id in body.shipment_ids:
        try:
            shipment = ensure_shipment_access(session, principal, shipment_id)
        except HTTPException as exc:
            if exc.status_code == 404:
                skipped.append(shipment_id)
                continue
            raise
        if shipment.status != ShipmentStatus.CREATED.value:
            skipped.append(shipment_id)
            continue
        pages.append((shipment, _order_for_shipment(session, shipment)))
    if not pages:
        raise _error(409, "no_printable_labels", "所选出单都没有可打印的面单")

    pdf = render_labels(pages, sender=sender_address())
    filename = f"labels-{datetime.now(BUSINESS_TZ):%Y%m%d}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Skipped-Shipments": ",".join(str(shipment_id) for shipment_id in skipped),
        },
    )


def _paris_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(BUSINESS_TZ).isoformat(timespec="seconds")


def _csv_value(value: object) -> str:
    return "" if value is None else str(value)


def _export_rows(session: Session, statement, delivery_modes: dict[str, str]):
    """Yield the CSV in batches, keeping the BOM at the very start."""
    yield b"\xef\xbb\xbf"

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(EXPORT_COLUMNS)
    yield buffer.getvalue().encode("utf-8")
    buffer.seek(0)
    buffer.truncate(0)

    result = session.execute(statement.execution_options(yield_per=EXPORT_BATCH_SIZE))
    for index, (shipment, merchant_code) in enumerate(result, start=1):
        writer.writerow(
            [
                _paris_timestamp(shipment.created_at),
                merchant_code,
                shipment.order_ref,
                shipment.reference,
                shipment.carrier,
                shipment.service,
                delivery_modes.get(shipment.service, ""),
                shipment.status,
                _csv_value(shipment.tracking_number),
                _csv_value(shipment.tracking_status),
                _csv_value(shipment.price_eur),
                _csv_value(shipment.fallback_reason),
            ]
        )
        if index % EXPORT_BATCH_SIZE == 0:
            yield buffer.getvalue().encode("utf-8")
            buffer.seek(0)
            buffer.truncate(0)
    if buffer.tell():
        yield buffer.getvalue().encode("utf-8")


@router.get(
    "/export.csv",
    responses=error_responses(401, 403, 422),
    summary="Export shipments as a UTF-8 CSV (Excel friendly)",
)
def export_shipments(
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_viewer)],
    merchant_code: Annotated[str | None, Query()] = None,
    status: Annotated[ExportStatus | None, Query()] = None,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
) -> StreamingResponse:
    # An API key is forced to its own merchant; asking for another one is a 403.
    if principal.merchant_code is not None and merchant_code:
        ensure_merchant(principal, merchant_code)
    effective_merchant = (
        principal.merchant_code if principal.merchant_code is not None else merchant_code
    )

    conditions = []
    if effective_merchant:
        conditions.append(Merchant.code == effective_merchant)
    if status is not None:
        conditions.append(Shipment.status == status)
    if date_from is not None:
        conditions.append(
            Shipment.created_at
            >= datetime.combine(date_from, time.min, tzinfo=BUSINESS_TZ)
        )
    if date_to is not None:
        # Europe/Paris day boundary: date_to covers the whole day, hence +1 day exclusive.
        next_day = date_to + timedelta(days=1)
        conditions.append(
            Shipment.created_at < datetime.combine(next_day, time.min, tzinfo=BUSINESS_TZ)
        )

    statement = (
        select(Shipment, Merchant.code)
        .join(Merchant, Shipment.merchant_id == Merchant.id)
        .where(*conditions)
        .order_by(Shipment.created_at.asc(), Shipment.id.asc())
    )
    delivery_modes = {tariff.service: tariff.delivery_mode for tariff in get_tariffs()}
    filename = f"shipments-{datetime.now(BUSINESS_TZ):%Y%m%d}.csv"
    return StreamingResponse(
        _export_rows(session, statement, delivery_modes),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "",
    response_model=ShipmentPage,
    responses=error_responses(401, 403, 422),
    summary="List shipments",
)
def list_shipments(
    session: Annotated[Session, Depends(get_session)],
    merchant_code: Annotated[str, Query()],
    principal: Annotated[Principal, Depends(require_viewer)],
    status: Annotated[ShipmentStatusFilter | None, Query()] = None,
    carrier: Annotated[str | None, Query()] = None,
    q: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ShipmentPage:
    ensure_merchant(principal, merchant_code)
    merchant = session.scalar(select(Merchant).where(Merchant.code == merchant_code))
    if merchant is None:
        return ShipmentPage(items=[], total=0, page=page, page_size=page_size)

    conditions = [Shipment.merchant_id == merchant.id]
    if status is not None:
        conditions.append(Shipment.status == status)
    if carrier is not None:
        conditions.append(Shipment.carrier == carrier)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        conditions.append(
            or_(
                Shipment.order_ref.ilike(pattern, escape="\\"),
                Shipment.tracking_number.ilike(pattern, escape="\\"),
                Shipment.reference.ilike(pattern, escape="\\"),
            )
        )

    total = (
        session.scalar(
            select(func.count()).select_from(Shipment).where(*conditions)
        )
        or 0
    )
    shipments = session.scalars(
        select(Shipment)
        .where(*conditions)
        .order_by(Shipment.created_at.desc(), Shipment.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return ShipmentPage(
        items=[_shipment_out(shipment) for shipment in shipments],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{shipment_id}",
    response_model=ShipmentOut,
    responses=error_responses(401, 403, 404),
    summary="Get a shipment",
)
def get_shipment(
    shipment_id: int,
    session: Annotated[Session, Depends(get_session)],
    service: Annotated[ShippingService, Depends(get_shipping_service)],
    principal: Annotated[Principal, Depends(require_viewer)],
) -> ShipmentOut:
    shipment = ensure_shipment_access(session, principal, shipment_id)
    alternatives: tuple[FallbackOptionOut, ...] = ()
    if shipment.status == ShipmentStatus.FAILED.value:
        try:
            alternatives = tuple(
                FallbackOptionOut(**asdict(option))
                for option in service.alternatives_for(shipment_id)
            )
        except Exception:
            # Recomputing quotes is best-effort: a pricing failure must not hide
            # the shipment detail.
            logger.exception("Could not recompute alternatives for shipment %s", shipment_id)
    return _shipment_out(shipment, alternatives)


@router.post(
    "/{shipment_id}/cancel",
    response_model=ShipmentOut,
    responses=error_responses(401, 403, 404, 409, 502),
    summary="Cancel a created or failed shipment",
)
def cancel_shipment(
    shipment_id: int,
    body: ShipmentCancel,
    session: Annotated[Session, Depends(get_session)],
    service: Annotated[ShippingService, Depends(get_shipping_service)],
    principal: Annotated[Principal, Depends(require_operator)],
) -> ShipmentOut:
    shipment = ensure_shipment_access(session, principal, shipment_id)
    try:
        service.cancel(shipment_id, body.reason, cancelled_by=principal.subject or None)
    except InvalidTransition as exc:
        raise _error(
            409,
            "not_cancellable",
            "只有已出单或出单失败的运单才能作废",
        ) from exc
    except CarrierError as exc:
        raise _error(502, "carrier_error", f"渠道作废失败：{exc.message}") from exc

    session.refresh(shipment)
    return _shipment_out(shipment)


@router.post(
    "/{shipment_id}/confirm-fallback",
    response_model=ShipmentOut,
    responses=error_responses(401, 403, 404, 409, 422),
    summary="Confirm a fallback channel for a failed shipment",
)
def confirm_fallback(
    shipment_id: int,
    body: FallbackConfirm,
    session: Annotated[Session, Depends(get_session)],
    service: Annotated[ShippingService, Depends(get_shipping_service)],
    principal: Annotated[Principal, Depends(require_operator)],
) -> ShipmentOut:
    shipment = ensure_shipment_access(session, principal, shipment_id)
    request = _restored_request(session, shipment, body.carrier, body.service)
    try:
        service.retry_with(shipment_id, body.carrier, body.service, request)
    except InvalidTransition as exc:
        raise _error(409, "invalid_state", "只有失败的出单才能确认备选渠道") from exc
    except ValueError as exc:
        raise _error(422, "fallback_not_allowed", f"不能使用该备选渠道：{exc}") from exc

    session.refresh(shipment)
    return _shipment_out(shipment)


@router.post(
    "/{shipment_id}/resolve",
    response_model=ShipmentOut,
    responses=error_responses(401, 403, 404, 409, 422),
    summary="Settle an unknown shipment by looking the label up",
)
def resolve_unknown(
    shipment_id: int,
    session: Annotated[Session, Depends(get_session)],
    service: Annotated[ShippingService, Depends(get_shipping_service)],
    principal: Annotated[Principal, Depends(require_operator)],
) -> ShipmentOut:
    shipment = ensure_shipment_access(session, principal, shipment_id)
    request = _restored_request(session, shipment, shipment.carrier, shipment.service)
    try:
        service.resolve_unknown(shipment_id, request)
    except InvalidTransition as exc:
        raise _error(409, "invalid_state", "该出单当前不能核实") from exc

    session.refresh(shipment)
    return _shipment_out(shipment)


@router.get(
    "/{shipment_id}/label.pdf",
    responses=error_responses(401, 403, 404, 409),
    summary="Download the label PDF",
)
def download_label(
    shipment_id: int,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_viewer)],
) -> Response:
    shipment = ensure_shipment_access(session, principal, shipment_id)
    if shipment.status != ShipmentStatus.CREATED.value:
        raise _error(409, "label_not_ready", "出单成功后才能下载面单")
    order = _order_for_shipment(session, shipment)
    pdf = render_label(shipment=shipment, order=order, sender=sender_address())
    filename = shipment.reference.encode("latin-1", "replace").decode("latin-1")
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}.pdf"'},
    )
