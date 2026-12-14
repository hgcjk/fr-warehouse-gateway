"""订单导入（CSV / JSON）与订单列表。"""

import csv
import io
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.api.auth_deps import ensure_merchant, require_operator, require_viewer
from app.api.routes.shipments import _shipment_out
from app.core.errors import error_responses
from app.core.security import Principal
from app.db.session import get_session
from app.models.merchant import Merchant
from app.models.order import Order
from app.models.shipment import Shipment, ShipmentStatus
from app.schemas.orders import (
    ImportIssue,
    OrderImportRequest,
    OrderImportResult,
    OrderIn,
    OrderOut,
    OrderPage,
    OrderUpdate,
    ShipmentSummary,
)
from app.schemas.shipments import ShipmentOut
from app.shipping.idempotency import active_shipment_filter

router = APIRouter(prefix="/orders", tags=["orders"])

OrderStatusFilter = Literal["none", "pending", "creating", "created", "failed", "unknown"]

_ORDER_FIELDS = frozenset(OrderIn.model_fields)
_OPTIONAL_CSV_FIELDS = ("country", "length_cm", "width_cm", "height_cm")
_DUPLICATE_ROW_REASON = "订单号在本次导入中重复"
_EXISTING_ROW_REASON = "订单已存在"

_FIELD_LABELS = {
    "order_ref": "订单号",
    "recipient_name": "收件人",
    "address_line": "地址",
    "city": "城市",
    "postcode": "邮编",
    "country": "国家",
    "weight_kg": "重量",
    "length_cm": "长度",
    "width_cm": "宽度",
    "height_cm": "高度",
}
_VALIDATION_REASONS = {
    "missing": "缺失",
    "string_type": "必须是文本",
    "string_too_short": "长度过短",
    "string_too_long": "长度过长",
    "decimal_parsing": "必须是数字",
    "decimal_type": "必须是数字",
    "greater_than": "必须大于 0",
    "less_than_equal": "超过上限",
    "float_parsing": "必须是数字",
    "int_parsing": "必须是整数",
}


def _merchant_or_404(session: Session, merchant_code: str) -> Merchant:
    merchant = session.scalar(select(Merchant).where(Merchant.code == merchant_code))
    if merchant is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "merchant_not_found", "message": f"商户不存在：{merchant_code}"},
        )
    return merchant


def _order_or_404(session: Session, principal: Principal, order_id: int) -> Order:
    """Load an order, hiding another merchant's row behind the same 404."""
    order = session.get(Order, order_id)
    if order is None:
        raise _order_not_found(order_id)
    if principal.merchant_code is not None:
        merchant = session.get(Merchant, order.merchant_id)
        if merchant is None or merchant.code != principal.merchant_code:
            raise _order_not_found(order_id)
    return order


def _order_not_found(order_id: int) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "order_not_found", "message": f"订单不存在：{order_id}"},
    )


def _insert_orders(session: Session, merchant_id: int, orders: list[OrderIn]) -> set[str]:
    """Insert new orders, letting the unique key drop the ones already stored."""
    if not orders:
        return set()
    values = [
        {
            "merchant_id": merchant_id,
            "order_ref": order.order_ref,
            "recipient_name": order.recipient_name,
            "address_line": order.address_line,
            "city": order.city,
            "postcode": order.postcode,
            "country": order.country,
            "weight_kg": order.weight_kg,
            "length_cm": order.length_cm,
            "width_cm": order.width_cm,
            "height_cm": order.height_cm,
        }
        for order in orders
    ]
    statement = (
        pg_insert(Order)
        .values(values)
        .on_conflict_do_nothing(index_elements=["merchant_id", "order_ref"])
        .returning(Order.order_ref)
    )
    return set(session.execute(statement).scalars().all())


def import_order_rows(
    session: Session,
    merchant_id: int,
    rows: list[tuple[int, OrderIn]],
    errors: list[ImportIssue] | None = None,
) -> OrderImportResult:
    """Import validated rows: keep the first occurrence, skip existing orders."""
    skipped: list[ImportIssue] = []
    seen: set[str] = set()
    unique: list[tuple[int, OrderIn]] = []
    for row, order in rows:
        if order.order_ref in seen:
            skipped.append(
                ImportIssue(row=row, order_ref=order.order_ref, reason=_DUPLICATE_ROW_REASON)
            )
            continue
        seen.add(order.order_ref)
        unique.append((row, order))

    inserted = _insert_orders(session, merchant_id, [order for _, order in unique])
    for row, order in unique:
        if order.order_ref not in inserted:
            skipped.append(
                ImportIssue(row=row, order_ref=order.order_ref, reason=_EXISTING_ROW_REASON)
            )

    skipped.sort(key=lambda issue: issue.row)
    return OrderImportResult(created=len(inserted), skipped=skipped, errors=list(errors or []))


def _validation_reason(exc: ValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors():
        location = [part for part in error.get("loc", ()) if part != "body"]
        field = str(location[0]) if location else ""
        label = _FIELD_LABELS.get(field, field or "数据")
        reason = _VALIDATION_REASONS.get(error.get("type", ""), "格式不正确")
        parts.append(f"{label}{reason}")
    return "；".join(parts) if parts else "订单数据不合法"


def parse_orders_csv(text: str) -> tuple[list[tuple[int, OrderIn]], list[ImportIssue]]:
    """Validate CSV rows one by one; 1-based row numbers count data rows only."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    rows: list[tuple[int, OrderIn]] = []
    errors: list[ImportIssue] = []
    for row_number, raw in enumerate(reader, start=1):
        data = {key: value for key, value in raw.items() if key in _ORDER_FIELDS}
        for key in _OPTIONAL_CSV_FIELDS:
            if data.get(key) in (None, ""):
                data.pop(key, None)
        try:
            order = OrderIn.model_validate(data)
        except ValidationError as exc:
            order_ref = data.get("order_ref")
            errors.append(
                ImportIssue(
                    row=row_number,
                    order_ref=order_ref if isinstance(order_ref, str) and order_ref else None,
                    reason=_validation_reason(exc),
                )
            )
            continue
        rows.append((row_number, order))
    return rows, errors


@router.post(
    "/import",
    response_model=OrderImportResult,
    responses=error_responses(401, 403, 404, 422),
    summary="Import orders from JSON",
)
def import_orders(
    body: OrderImportRequest,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_operator)],
) -> OrderImportResult:
    ensure_merchant(principal, body.merchant_code)
    merchant = _merchant_or_404(session, body.merchant_code)
    result = import_order_rows(session, merchant.id, list(enumerate(body.orders, start=1)))
    session.commit()
    return result


@router.post(
    "/import.csv",
    response_model=OrderImportResult,
    responses=error_responses(401, 403, 400, 404, 422),
    summary="Import orders from a CSV file",
)
def import_orders_csv(
    merchant_code: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_operator)],
) -> OrderImportResult:
    ensure_merchant(principal, merchant_code)
    merchant = _merchant_or_404(session, merchant_code)
    try:
        text = file.file.read().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_csv", "message": "CSV 文件必须是 UTF-8 编码"},
        ) from exc

    rows, errors = parse_orders_csv(text)
    result = import_order_rows(session, merchant.id, rows, errors)
    session.commit()
    return result


def _order_out(order: Order, shipment: Shipment | None) -> OrderOut:
    summary = None
    if shipment is not None:
        summary = ShipmentSummary(
            id=shipment.id,
            status=shipment.status,
            carrier=shipment.carrier,
            service=shipment.service,
            tracking_number=shipment.tracking_number,
        )
    return OrderOut(
        id=order.id,
        order_ref=order.order_ref,
        recipient_name=order.recipient_name,
        address_line=order.address_line,
        city=order.city,
        postcode=order.postcode,
        country=order.country,
        weight_kg=order.weight_kg,
        length_cm=order.length_cm,
        width_cm=order.width_cm,
        height_cm=order.height_cm,
        created_at=order.created_at,
        shipment=summary,
    )


@router.get(
    "/{order_id}/shipments",
    response_model=list[ShipmentOut],
    responses=error_responses(401, 403, 404),
    summary="List the full shipment history of an order",
)
def list_order_shipments(
    order_id: int,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_viewer)],
) -> list[ShipmentOut]:
    """Every shipment of the order, newest first, including cancelled history."""
    order = _order_or_404(session, principal, order_id)
    shipments = session.scalars(
        select(Shipment)
        .where(
            Shipment.merchant_id == order.merchant_id,
            Shipment.order_ref == order.order_ref,
        )
        .order_by(Shipment.created_at.desc(), Shipment.id.desc())
    ).all()
    return [_shipment_out(shipment) for shipment in shipments]


@router.patch(
    "/{order_id}",
    response_model=OrderOut,
    responses=error_responses(401, 403, 404, 409, 422),
    summary="Edit an order that has not been shipped yet",
)
def update_order(
    order_id: int,
    body: OrderUpdate,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_operator)],
) -> OrderOut:
    order = _order_or_404(session, principal, order_id)
    shipment = session.scalar(
        select(Shipment).where(
            Shipment.merchant_id == order.merchant_id,
            Shipment.order_ref == order.order_ref,
            active_shipment_filter(),
        )
    )
    if shipment is not None and shipment.status != ShipmentStatus.FAILED.value:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "order_locked",
                "message": (
                    f"订单已出单，当前运单状态为 {shipment.status}，不能修改"
                ),
            },
        )

    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(order, field, value)
    session.commit()
    session.refresh(order)
    return _order_out(order, shipment)


@router.get(
    "",
    response_model=OrderPage,
    responses=error_responses(401, 403, 422),
    summary="List orders",
)
def list_orders(
    session: Annotated[Session, Depends(get_session)],
    merchant_code: Annotated[str, Query()],
    principal: Annotated[Principal, Depends(require_viewer)],
    status: Annotated[OrderStatusFilter | None, Query()] = None,
    carrier: Annotated[str | None, Query()] = None,
    q: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> OrderPage:
    ensure_merchant(principal, merchant_code)
    merchant = session.scalar(select(Merchant).where(Merchant.code == merchant_code))
    if merchant is None:
        return OrderPage(items=[], total=0, page=page, page_size=page_size)

    shipment_join = and_(
        Shipment.merchant_id == Order.merchant_id,
        Shipment.order_ref == Order.order_ref,
        active_shipment_filter(),
    )
    conditions = [Order.merchant_id == merchant.id]
    if status is not None:
        if status == "none":
            conditions.append(Shipment.id.is_(None))
        else:
            conditions.append(Shipment.status == status)
    if carrier is not None:
        conditions.append(Shipment.carrier == carrier)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        conditions.append(
            or_(
                Order.order_ref.ilike(pattern, escape="\\"),
                Order.recipient_name.ilike(pattern, escape="\\"),
            )
        )

    total = (
        session.scalar(
            select(func.count())
            .select_from(Order)
            .outerjoin(Shipment, shipment_join)
            .where(*conditions)
        )
        or 0
    )
    rows = session.execute(
        select(Order, Shipment)
        .outerjoin(Shipment, shipment_join)
        .where(*conditions)
        .order_by(Order.created_at.desc(), Order.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return OrderPage(
        items=[_order_out(order, shipment) for order, shipment in rows],
        total=total,
        page=page,
        page_size=page_size,
    )
