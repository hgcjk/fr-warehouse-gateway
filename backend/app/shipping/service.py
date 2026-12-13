"""Shipping orchestration (ADR 0002): idempotent claim, state machine, unknown lookup.

One short transaction claims the business key; the carrier call happens outside any
transaction. A read timeout on create-label is recorded as ``unknown`` and settled
immediately by looking the label up by reference (look up first, retry only when
the carrier confirms nothing was created).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.carriers.base import Address, CarrierAdapter, LabelRequest
from app.carriers.errors import CarrierError, UnknownOutcomeError
from app.models.shipment import Shipment, ShipmentStatus
from app.rating.pipeline import Parcel
from app.shipping.idempotency import claim, make_reference, request_hash
from app.shipping.state_machine import transition

TERMINAL_STATUSES = frozenset({ShipmentStatus.CREATED, ShipmentStatus.FAILED})
# Carrier calls allowed for one shipment before an unknown outcome goes to a human;
# bounds the unknown -> lookup -> retry loop when a carrier keeps timing out.
MAX_ATTEMPTS = 3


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

    def fingerprint(self) -> str:
        """SHA-256 over every business field; the Idempotency-Key itself is excluded."""
        return request_hash(
            {
                "merchant_id": self.merchant_id,
                "merchant_code": self.merchant_code,
                "order_ref": self.order_ref,
                "carrier": self.carrier,
                "service": self.service,
                "sender": asdict(self.sender),
                "recipient": asdict(self.recipient),
                "parcel": asdict(self.parcel),
                "price_eur": self.price_eur,
                "pickup_point_id": self.pickup_point_id,
                "order_id": self.order_id,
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
    ) -> None:
        self.session_factory = session_factory
        self.adapters = adapters
        self.wait_timeout = wait_timeout
        self.poll_interval = poll_interval
        self.clock = clock
        self.sleep = sleep

    def create(self, req: ShipmentRequest) -> ShipmentOutcome:
        values = {
            "merchant_id": req.merchant_id,
            "order_ref": req.order_ref,
            "order_id": req.order_id,
            "reference": make_reference(req.merchant_code, req.order_ref),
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
        if status is ShipmentStatus.UNKNOWN:
            return self._resolve_unknown(shipment_id, req, created_now=False)
        if status is ShipmentStatus.FAILED and self._claim_retry(shipment_id):
            return self._call_carrier(shipment_id, req, created_now=False)
        return self._wait(shipment_id)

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
            return self._commit_outcome(session, shipment, created_now)

    @staticmethod
    def _commit_outcome(
        session: Session, shipment: Shipment, created_now: bool
    ) -> ShipmentOutcome:
        session.flush()
        outcome = ShippingService._to_outcome(shipment, created_now)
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
    def _to_outcome(shipment: Shipment, created_now: bool) -> ShipmentOutcome:
        return ShipmentOutcome(
            shipment_id=shipment.id,
            reference=shipment.reference,
            status=ShipmentStatus(shipment.status),
            carrier=shipment.carrier,
            service=shipment.service,
            tracking_number=shipment.tracking_number,
            created_now=created_now,
            last_error=shipment.last_error,
        )
