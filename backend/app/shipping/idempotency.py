"""Idempotency helpers: request fingerprints, references and the shipment claim.

The business key ``(merchant_id, order_ref)`` decides who may call the carrier;
``INSERT ... ON CONFLICT DO NOTHING`` is the concurrency guard. ADR 0006 makes the
business key a partial unique index that ignores cancelled history, so every
"current shipment for this order" query must use :func:`active_shipment_filter`.
The optional ``Idempotency-Key`` is a secondary key, scoped to one merchant and
kept for 24 hours; replaying an old key after a cancellation returns the
cancelled shipment instead of reissuing. Neither function commits: the caller
owns the transaction.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.shipment import Shipment, ShipmentStatus

IDEMPOTENCY_KEY_TTL = timedelta(hours=24)
MAX_REFERENCE_LENGTH = 40


def active_shipment_filter() -> ColumnElement[bool]:
    """SQL condition that matches the current (non-cancelled) shipment of an order.

    A cancelled row is history: it must never participate in business-key lookups,
    order joins, pending-order counts or any other "current shipment" query.
    """
    return Shipment.status != ShipmentStatus.CANCELLED.value


def _json_default(value: Any) -> str:
    if isinstance(value, Decimal):
        # Use the value as given (before any normalize()) so 12.30 and 12.3 differ.
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"object of type {type(value).__name__} is not JSON serializable")


def request_hash(payload: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical JSON form of ``payload``."""
    canonical = json.dumps(
        dict(payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class IdempotencyConflict(Exception):
    """The same business key or Idempotency-Key was used with a different request body."""

    def __init__(
        self,
        shipment_id: int | None,
        message: str = "the same idempotency key was used with a different request fingerprint",
    ) -> None:
        super().__init__(message)
        self.shipment_id = shipment_id


def make_reference(merchant_code: str, order_ref: str) -> str:
    """Reference sent to the carrier; it never changes across retries (ADR 0002)."""
    reference = f"OW-{merchant_code}-{order_ref}"
    if len(reference) <= MAX_REFERENCE_LENGTH:
        return reference
    digest = hashlib.sha1(order_ref.encode("utf-8")).hexdigest()
    return f"OW-{merchant_code}-{digest}"[:MAX_REFERENCE_LENGTH]


def _find_by_idempotency_key(session: Session, values: dict) -> Shipment | None:
    key = values.get("idempotency_key")
    if key is None:
        return None
    cutoff = datetime.now(UTC) - IDEMPOTENCY_KEY_TTL
    # Deliberately no active_shipment_filter: ADR 0006 says replaying an old key
    # after a cancellation returns the cancelled shipment, not a new one.
    return session.execute(
        select(Shipment)
        .where(
            Shipment.merchant_id == values["merchant_id"],
            Shipment.idempotency_key == key,
            Shipment.created_at >= cutoff,
        )
        .order_by(Shipment.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def claim(session: Session, values: dict) -> tuple[Shipment, bool]:
    """Try to insert the shipment; return ``(shipment, True)`` only for the winner.

    A lost insert reads the existing row and either returns it (same fingerprint)
    or raises :class:`IdempotencyConflict`. The caller must commit.
    """
    existing_for_key = _find_by_idempotency_key(session, values)
    if existing_for_key is not None:
        if existing_for_key.request_hash != values["request_hash"]:
            raise IdempotencyConflict(
                existing_for_key.id,
                "the same Idempotency-Key was used with a different request fingerprint",
            )
        return existing_for_key, False

    statement = (
        insert(Shipment)
        .values(**values)
        # No conflict target on purpose: two racing inserts for the same order collide
        # on both the partial UNIQUE(merchant_id, order_ref) WHERE status <> 'cancelled'
        # and UNIQUE(reference), and PostgreSQL may check the reference index first.
        # A targeted ON CONFLICT would then raise IntegrityError instead of letting
        # the loser read the winner's row.
        .on_conflict_do_nothing()
        .returning(Shipment.id)
    )
    new_id = session.execute(statement).scalar_one_or_none()
    if new_id is not None:
        shipment = session.get(Shipment, new_id)
        if shipment is None:  # pragma: no cover - the inserting transaction must see its row
            raise RuntimeError(f"shipment {new_id} is not visible after insert")
        return shipment, True

    existing = session.execute(
        select(Shipment).where(
            Shipment.merchant_id == values["merchant_id"],
            Shipment.order_ref == values["order_ref"],
            active_shipment_filter(),
        )
    ).scalar_one_or_none()
    if existing is None:
        # The insert lost on another unique key (a reference taken by a different
        # order or by cancelled history), not on the business key: that is a data
        # error, not idempotency.
        raise RuntimeError(f"reference {values['reference']!r} is already used by another order")
    if existing.request_hash != values["request_hash"]:
        raise IdempotencyConflict(
            existing.id,
            "the same merchant/order_ref was used with a different request fingerprint",
        )
    return existing, False
