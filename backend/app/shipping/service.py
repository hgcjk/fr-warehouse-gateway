"""Shipping orchestration (ADR 0002): idempotent claim, state machine, unknown lookup.

One short transaction claims the business key; the carrier call happens outside any
transaction. A read timeout on create-label is recorded as ``unknown`` and settled
immediately by looking the label up by reference (look up first, retry only when
the carrier confirms nothing was created).
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.carriers.base import Address, CarrierAdapter, LabelRequest
from app.carriers.errors import (
    CancelNotSupported,
    CarrierError,
    RetryableError,
    UnknownOutcomeError,
)
from app.carriers.fallback import FallbackDecision, FallbackOption, FallbackPolicy, decide
from app.models.alert import Alert
from app.models.merchant import Merchant
from app.models.order import Order
from app.models.shipment import Shipment, ShipmentStatus
from app.rating.pipeline import Parcel, Quote
from app.shipping.idempotency import claim, make_reference, request_hash
from app.shipping.state_machine import InvalidTransition, transition

logger = logging.getLogger(__name__)

TERMINAL_STATUSES = frozenset(
    {ShipmentStatus.CREATED, ShipmentStatus.FAILED, ShipmentStatus.CANCELLED}
)
# Carrier calls allowed for one shipment before an unknown outcome goes to a human;
# bounds the unknown -> lookup -> retry loop when a carrier keeps timing out.
MAX_ATTEMPTS = 3
CENT = Decimal("0.01")
# Written to last_error when the channel has no online cancellation API (ADR 0006).
CANCEL_NOT_SUPPORTED_MESSAGE = "渠道不支持在线作废，需到渠道后台手动作废"
# Ruff's B008: a dataclass instance (even frozen) is still a call; keep one shared default.
DEFAULT_FALLBACK_POLICY = FallbackPolicy()
_FALLBACK_SUFFIX = re.compile(r"-F(\d+)$")


@dataclass(frozen=True)
class ShipmentRequest:
    merchant_id: int
    merchant_code: str
    order_ref: str
    carrier: str
    service: str
    sender: Address
    recipient: Address
    parcel: Parcel
    price_eur: Decimal | None = None
    pickup_point_id: str | None = None
    order_id: int | None = None
    idempotency_key: str | None = None
    # Delivery mode of the original choice; it is part of the fingerprint and
    # constrains which quotes may be used as a fallback.
    delivery_mode: str = "home"

    def fingerprint(self) -> str:
        """SHA-256 over the caller's business intent only; the key itself is excluded.

        Price comes from the tariff of the day and the sender from configuration,
        so including them (or the order's recipient/parcel data) would turn a
        harmless pricing or config change into a spurious replay conflict.
        """
        return request_hash(
            {
                "merchant_code": self.merchant_code,
                "order_ref": self.order_ref,
                "carrier": self.carrier,
                "service": self.service,
                "delivery_mode": self.delivery_mode,
                "pickup_point_id": self.pickup_point_id,
            }
        )


@dataclass(frozen=True)
class ShipmentOutcome:
    shipment_id: int
    reference: str
    status: ShipmentStatus
    carrier: str
    service: str
    tracking_number: str | None
    created_now: bool
    last_error: str | None
    fallback_reason: str | None = None
    alternatives: tuple[FallbackOption, ...] = ()


class ShippingService:
    """Create labels at most once per business key and settle unknown outcomes."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        adapters: Mapping[str, CarrierAdapter],
        *,
        wait_timeout: float = 15.0,
        poll_interval: float = 0.2,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        quoter: Callable[[ShipmentRequest], list[Quote]] | None = None,
        fallback_policy: FallbackPolicy = DEFAULT_FALLBACK_POLICY,
    ) -> None:
        self.session_factory = session_factory
        self.adapters = adapters
        self.wait_timeout = wait_timeout
        self.poll_interval = poll_interval
        self.clock = clock
        self.sleep = sleep
        self.quoter = quoter
        self.fallback_policy = fallback_policy

    def create(self, req: ShipmentRequest) -> ShipmentOutcome:
        values = {
            "merchant_id": req.merchant_id,
            "order_ref": req.order_ref,
            "order_id": req.order_id,
            "reference": self._reference_for(req),
            "carrier": req.carrier,
            "service": req.service,
            "status": ShipmentStatus.PENDING.value,
            "price_eur": req.price_eur,
            "idempotency_key": req.idempotency_key,
            "request_hash": req.fingerprint(),
            "attempts": 0,
        }
        with self.session_factory() as session:
            shipment, claimed = claim(session, values)
            shipment_id = shipment.id
            status = ShipmentStatus(shipment.status)
            session.commit()

        if claimed:
            self._start_creating(shipment_id)
            return self._call_carrier(shipment_id, req, created_now=True)

        if status is ShipmentStatus.CREATED:
            return self._read_outcome(shipment_id)
        if status is ShipmentStatus.CANCELLED:
            # Replaying the Idempotency-Key of a cancelled shipment returns that
            # cancelled row; reissuing needs a new key or no key (ADR 0006).
            return self._read_outcome(shipment_id)
        if status is ShipmentStatus.UNKNOWN:
            return self._resolve_unknown(shipment_id, req, created_now=False)
        if status is ShipmentStatus.FAILED and self._claim_retry(shipment_id):
            return self._call_carrier(shipment_id, req, created_now=False)
        return self._wait(shipment_id)

    def _reference_for(self, req: ShipmentRequest) -> str:
        """Reference for a new row: the base reference, or ``-R{n}`` after cancellations.

        ``n`` is the number of cancelled shipments of this order. Counting all rows
        (which equals the cancelled count whenever no current row exists) also
        covers the race where the current shipment is cancelled between this count
        and the insert, so the new reference cannot collide with the old one.
        """
        with self.session_factory() as session:
            existing = session.scalar(
                select(func.count())
                .select_from(Shipment)
                .where(
                    Shipment.merchant_id == req.merchant_id,
                    Shipment.order_ref == req.order_ref,
                )
            ) or 0
        if existing == 0:
            return make_reference(req.merchant_code, req.order_ref)
        return make_reference(req.merchant_code, f"{req.order_ref}-R{existing}")

    def cancel(
        self,
        shipment_id: int,
        reason: str,
        cancelled_by: str | None = None,
    ) -> ShipmentOutcome:
        """Cancel a created/failed shipment and close its open alerts (ADR 0006).

        A created shipment is cancelled at the carrier first. ``CancelNotSupported``
        still cancels the local row but writes a note that a human must cancel the
        real label. Any other carrier error leaves the shipment untouched and lets
        the caller translate it to a 502.
        """
        with self.session_factory() as session:
            shipment = self._get(session, shipment_id)
            current = ShipmentStatus(shipment.status)
            if current not in {ShipmentStatus.CREATED, ShipmentStatus.FAILED}:
                raise InvalidTransition(
                    f"shipment {shipment_id}: only a created or failed shipment can be "
                    f"cancelled (current: {current.value})"
                )
            carrier = shipment.carrier
            reference = shipment.reference
            tracking_number = shipment.tracking_number

        cancel_supported = True
        if current is ShipmentStatus.CREATED:
            try:
                self.adapters[carrier].cancel_label(reference, tracking_number)
            except CancelNotSupported:
                cancel_supported = False

        now = datetime.now(UTC)
        with self.session_factory() as session:
            # Lock the row so two cancels cannot both transition it.
            shipment = session.execute(
                select(Shipment).where(Shipment.id == shipment_id).with_for_update()
            ).scalar_one_or_none()
            if shipment is None:
                raise LookupError(f"shipment {shipment_id} not found")
            current = ShipmentStatus(shipment.status)
            if current is ShipmentStatus.CANCELLED:
                # A concurrent cancel won; return the settled row instead of failing.
                session.rollback()
                return self._read_outcome(shipment_id)
            if current not in {ShipmentStatus.CREATED, ShipmentStatus.FAILED}:
                raise InvalidTransition(
                    f"shipment {shipment_id}: state changed to {current.value} while cancelling"
                )

            transition(shipment, ShipmentStatus.CANCELLED)
            shipment.cancelled_at = now
            shipment.cancel_reason = reason.strip()
            shipment.cancelled_by = cancelled_by
            if not cancel_supported:
                shipment.last_error = CANCEL_NOT_SUPPORTED_MESSAGE
            # The shipment can never be polled again, so its open alerts are closed
            # in the same transaction.
            session.execute(
                update(Alert)
                .where(Alert.shipment_id == shipment_id, Alert.state == "open")
                .values(state="resolved", resolved_at=now)
            )
            logger.info(
                "shipment cancelled",
                extra={"shipment_id": shipment_id, "reason": reason},
            )
            return self._commit_outcome(session, shipment, created_now=False)

    def resolve_unknown(
        self, shipment_id: int, request: ShipmentRequest | None = None
    ) -> ShipmentOutcome:
        """Settle an ``unknown`` shipment, looking the label up by reference first.

        Looking the label up is always safe. If the carrier confirms that no label
        exists, the retry needs the original sender/recipient/parcel: pass
        ``request`` when it is available. Without it the shipment stays ``unknown``
        with a note for a human rather than fabricating label data.
        """
        return self._resolve_unknown(shipment_id, request, created_now=False)

    def _start_creating(self, shipment_id: int) -> None:
        with self.session_factory() as session:
            shipment = self._get(session, shipment_id)
            transition(shipment, ShipmentStatus.CREATING)
            shipment.attempts += 1
            session.commit()

    def _claim_retry(self, shipment_id: int) -> bool:
        """Atomically take the failed -> creating retry right; only one caller wins."""
        with self.session_factory() as session:
            claimed_id = session.execute(
                update(Shipment)
                .where(
                    Shipment.id == shipment_id,
                    Shipment.status == ShipmentStatus.FAILED.value,
                )
                .values(
                    status=ShipmentStatus.CREATING.value,
                    attempts=Shipment.attempts + 1,
                )
                .returning(Shipment.id)
            ).scalar_one_or_none()
            session.commit()
        return claimed_id is not None

    def _call_carrier(
        self, shipment_id: int, req: ShipmentRequest, *, created_now: bool
    ) -> ShipmentOutcome:
        with self.session_factory() as session:
            shipment = self._get(session, shipment_id)
            reference = shipment.reference
            carrier = shipment.carrier
            service = shipment.service
            failed_price = shipment.price_eur
            fallback_reason = shipment.fallback_reason

        adapter = self.adapters[carrier]
        label_request = LabelRequest(
            reference=reference,
            service=service,
            sender=req.sender,
            recipient=req.recipient,
            parcel=req.parcel,
            pickup_point_id=req.pickup_point_id,
        )
        try:
            label = adapter.create_label(label_request)
        except UnknownOutcomeError as exc:
            self._record(
                shipment_id,
                ShipmentStatus.UNKNOWN,
                created_now=created_now,
                last_error=str(exc),
            )
            return self._resolve_unknown(shipment_id, req, created_now=created_now)
        except RetryableError as exc:
            # Retries already happened inside the adapter: this channel is out for
            # this call. Only the first fallback is attempted (fallback_reason empty).
            if self.quoter is not None and not fallback_reason:
                return self._fall_back(
                    shipment_id,
                    req,
                    carrier=carrier,
                    service=service,
                    failed_price=failed_price,
                    error_text=str(exc),
                    created_now=created_now,
                )
            return self._record(
                shipment_id,
                ShipmentStatus.FAILED,
                created_now=created_now,
                last_error=str(exc),
            )
        except CarrierError as exc:
            return self._record(
                shipment_id,
                ShipmentStatus.FAILED,
                created_now=created_now,
                last_error=str(exc),
            )
        return self._record(
            shipment_id,
            ShipmentStatus.CREATED,
            created_now=created_now,
            tracking_number=label.tracking_number,
        )

    def _fall_back(
        self,
        shipment_id: int,
        req: ShipmentRequest,
        *,
        carrier: str,
        service: str,
        failed_price: Decimal | None,
        error_text: str,
        created_now: bool,
    ) -> ShipmentOutcome:
        quotes = self.quoter(req)  # type: ignore[misc] - guarded by the caller
        excluded = {carrier} | {
            code for code, adapter in self.adapters.items() if not adapter.label_enabled
        }
        decision = decide(
            failed_carrier=carrier,
            failed_service=service,
            failed_price=failed_price,
            delivery_mode=req.delivery_mode,
            quotes=quotes,
            excluded_carriers=excluded,
            policy=self.fallback_policy,
            error_text=error_text,
        )
        if decision.kind == "switch":
            return self._switch_channel(shipment_id, req, decision, created_now=created_now)
        if decision.kind == "confirm":
            return self._record(
                shipment_id,
                ShipmentStatus.FAILED,
                created_now=created_now,
                last_error=f"{decision.reason}，差价超出阈值，需确认",
                alternatives=decision.alternatives,
            )
        return self._record(
            shipment_id,
            ShipmentStatus.FAILED,
            created_now=created_now,
            last_error=f"{error_text}，没有同派送方式的备选渠道",
        )

    def _switch_channel(
        self,
        shipment_id: int,
        req: ShipmentRequest,
        decision: FallbackDecision,
        *,
        created_now: bool,
    ) -> ShipmentOutcome:
        option = decision.option
        if option is None:  # pragma: no cover - "switch" always carries an option
            raise ValueError("switch decision without a fallback option")
        reference = make_reference(req.merchant_code, f"{req.order_ref}-F1")
        with self.session_factory() as session:
            shipment = self._get(session, shipment_id)
            shipment.carrier = option.carrier
            shipment.service = option.service
            shipment.price_eur = option.price_eur
            shipment.fallback_reason = decision.reason
            shipment.reference = reference
            shipment.attempts += 1
            session.commit()
        # The new channel gets the new reference; its own retries and lookup use it.
        return self._call_carrier(shipment_id, req, created_now=created_now)

    def alternatives_for(self, shipment_id: int) -> tuple[FallbackOption, ...]:
        """Recompute the fallback channels of a failed shipment from today's quotes.

        Alternatives are not stored: prices move with the tariff, so they are rebuilt
        on every read. A ``confirm`` decision returns every candidate; a ``switch``
        decision returns its single option so the merchant can still confirm it by
        hand. Other statuses have no alternatives. This method never writes.
        """
        if self.quoter is None:
            return ()
        # Imported lazily: app.shipping.quoting imports ShipmentRequest from this module.
        from app.shipping.quoting import sender_address

        with self.session_factory() as session:
            shipment = session.get(Shipment, shipment_id)
            if shipment is None or ShipmentStatus(shipment.status) is not ShipmentStatus.FAILED:
                return ()
            merchant = session.get(Merchant, shipment.merchant_id)
            if merchant is None:
                return ()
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
                return ()
            failed_carrier = shipment.carrier
            failed_service = shipment.service
            failed_price = shipment.price_eur
            error_text = shipment.last_error or "failed"
            # The original delivery mode is not stored; the service suffix is the
            # best guess until today's quote for the same channel confirms it.
            initial_mode = "pickup" if failed_service.endswith("_pickup") else "home"
            request = ShipmentRequest(
                merchant_id=merchant.id,
                merchant_code=merchant.code,
                order_ref=order.order_ref,
                carrier=failed_carrier,
                service=failed_service,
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
                price_eur=failed_price,
                order_id=order.id,
                delivery_mode=initial_mode,
            )

        quotes = self.quoter(request)
        failed_quote = next(
            (q for q in quotes if q.carrier == failed_carrier and q.service == failed_service),
            None,
        )
        delivery_mode = (
            failed_quote.delivery_mode if failed_quote is not None else initial_mode
        )
        request = replace(request, delivery_mode=delivery_mode)
        excluded = {failed_carrier} | {
            code for code, adapter in self.adapters.items() if not adapter.label_enabled
        }
        decision = decide(
            failed_carrier=failed_carrier,
            failed_service=failed_service,
            failed_price=failed_price,
            delivery_mode=delivery_mode,
            quotes=quotes,
            excluded_carriers=excluded,
            policy=self.fallback_policy,
            error_text=error_text,
        )
        if decision.kind == "switch":
            return (decision.option,) if decision.option is not None else ()
        if decision.kind == "confirm":
            return decision.alternatives
        return ()

    def retry_with(
        self,
        shipment_id: int,
        carrier: str,
        service: str,
        req: ShipmentRequest,
    ) -> ShipmentOutcome:
        """Create the label at a channel the merchant chose after a ``confirm``.

        Only a ``failed`` shipment can be retried. The chosen channel must be one
        of the current quotes and keep the original delivery mode.
        """
        with self.session_factory() as session:
            shipment = self._get(session, shipment_id)
            if ShipmentStatus(shipment.status) is not ShipmentStatus.FAILED:
                raise InvalidTransition(
                    f"shipment {shipment_id}: only a failed shipment can be retried "
                    f"with another channel (current: {shipment.status})"
                )
            current_reference = shipment.reference
            previous_price = shipment.price_eur

        if self.quoter is None:
            raise ValueError("没有报价器，无法确认备选渠道")
        quotes = self.quoter(req)
        matches = [q for q in quotes if q.carrier == carrier and q.service == service]
        if not matches:
            raise ValueError(f"渠道 {carrier}/{service} 不在当前报价中")
        quote = next((q for q in matches if q.delivery_mode == req.delivery_mode), None)
        if quote is None:
            raise ValueError("备选渠道的派送方式与原请求不同")
        if carrier not in self.adapters:
            raise ValueError(f"渠道 {carrier} 没有可用的适配器")

        extra = (
            Decimal("0.00")
            if previous_price is None
            else (quote.price - previous_price).quantize(CENT, rounding=ROUND_HALF_UP)
        )
        reason = f"用户确认改用 {carrier} {quote.service_name}，差价 {extra:+.2f} €"
        suffix = _FALLBACK_SUFFIX.search(current_reference)
        next_index = int(suffix.group(1)) + 1 if suffix else 2
        reference = make_reference(req.merchant_code, f"{req.order_ref}-F{next_index}")

        with self.session_factory() as session:
            claimed_id = session.execute(
                update(Shipment)
                .where(
                    Shipment.id == shipment_id,
                    Shipment.status == ShipmentStatus.FAILED.value,
                )
                .values(
                    status=ShipmentStatus.CREATING.value,
                    carrier=carrier,
                    service=service,
                    price_eur=quote.price,
                    fallback_reason=reason,
                    reference=reference,
                    attempts=Shipment.attempts + 1,
                )
                .returning(Shipment.id)
            ).scalar_one_or_none()
            session.commit()
        if claimed_id is None:
            raise InvalidTransition(f"shipment {shipment_id}: is no longer failed")
        return self._call_carrier(shipment_id, req, created_now=True)

    def _resolve_unknown(
        self,
        shipment_id: int,
        req: ShipmentRequest | None,
        *,
        created_now: bool,
    ) -> ShipmentOutcome:
        with self.session_factory() as session:
            # Only one caller may settle an unknown outcome; others wait for it.
            shipment = session.execute(
                select(Shipment)
                .where(Shipment.id == shipment_id)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if shipment is None or ShipmentStatus(shipment.status) is not ShipmentStatus.UNKNOWN:
                session.rollback()
                return self._wait(shipment_id)

            adapter = self.adapters[shipment.carrier]
            reference = shipment.reference
            try:
                label = adapter.find_label(reference)
            except CarrierError as exc:
                shipment.last_error = f"需人工核实：按参考号查单失败（{exc}）"
                return self._commit_outcome(session, shipment, created_now)

            if label is not None:
                transition(shipment, ShipmentStatus.CREATED)
                shipment.tracking_number = label.tracking_number
                shipment.last_error = None
                return self._commit_outcome(session, shipment, created_now)

            if req is None:
                shipment.last_error = (
                    "需人工核实：渠道确认没有该参考号的面单，但缺少原始请求数据，无法自动重试"
                )
                return self._commit_outcome(session, shipment, created_now)

            if shipment.attempts >= MAX_ATTEMPTS:
                shipment.last_error = (
                    f"需人工核实：已调用渠道 {shipment.attempts} 次仍未确认出单，停止自动重试"
                )
                return self._commit_outcome(session, shipment, created_now)

            # The carrier confirmed that no label exists: settle the row back to
            # creating under the same reference and call create-label once.
            transition(shipment, ShipmentStatus.CREATING)
            shipment.attempts += 1
            session.commit()

        return self._call_carrier(shipment_id, req, created_now=created_now)

    def _record(
        self,
        shipment_id: int,
        to: ShipmentStatus,
        *,
        created_now: bool,
        tracking_number: str | None = None,
        last_error: str | None = None,
        alternatives: tuple[FallbackOption, ...] = (),
    ) -> ShipmentOutcome:
        with self.session_factory() as session:
            shipment = self._get(session, shipment_id)
            transition(shipment, to)
            if tracking_number is not None:
                shipment.tracking_number = tracking_number
            if to is ShipmentStatus.CREATED:
                shipment.last_error = None
            if last_error is not None:
                shipment.last_error = last_error
            return self._commit_outcome(session, shipment, created_now, alternatives)

    @staticmethod
    def _commit_outcome(
        session: Session,
        shipment: Shipment,
        created_now: bool,
        alternatives: tuple[FallbackOption, ...] = (),
    ) -> ShipmentOutcome:
        session.flush()
        outcome = ShippingService._to_outcome(shipment, created_now, alternatives)
        session.commit()
        return outcome

    def _read_outcome(self, shipment_id: int) -> ShipmentOutcome:
        with self.session_factory() as session:
            return self._to_outcome(self._get(session, shipment_id), created_now=False)

    def _wait(self, shipment_id: int) -> ShipmentOutcome:
        deadline = self.clock() + self.wait_timeout
        while True:
            outcome = self._read_outcome(shipment_id)
            if outcome.status in TERMINAL_STATUSES or self.clock() >= deadline:
                return outcome
            self.sleep(self.poll_interval)

    @staticmethod
    def _get(session: Session, shipment_id: int) -> Shipment:
        shipment = session.get(Shipment, shipment_id)
        if shipment is None:
            raise LookupError(f"shipment {shipment_id} not found")
        return shipment

    @staticmethod
    def _to_outcome(
        shipment: Shipment,
        created_now: bool,
        alternatives: tuple[FallbackOption, ...] = (),
    ) -> ShipmentOutcome:
        return ShipmentOutcome(
            shipment_id=shipment.id,
            reference=shipment.reference,
            status=ShipmentStatus(shipment.status),
            carrier=shipment.carrier,
            service=shipment.service,
            tracking_number=shipment.tracking_number,
            created_now=created_now,
            last_error=shipment.last_error,
            fallback_reason=shipment.fallback_reason,
            alternatives=alternatives,
        )
