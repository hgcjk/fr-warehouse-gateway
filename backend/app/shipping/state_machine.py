"""Shipment state machine: pending -> creating -> created | failed | unknown (ADR 0002).

ADR 0006 adds the terminal ``cancelled`` state: only ``created`` and ``failed``
shipments may be cancelled.
"""

from __future__ import annotations

from app.models.shipment import Shipment, ShipmentStatus

ALLOWED_TRANSITIONS: dict[ShipmentStatus, frozenset[ShipmentStatus]] = {
    ShipmentStatus.PENDING: frozenset({ShipmentStatus.CREATING}),
    ShipmentStatus.CREATING: frozenset(
        {ShipmentStatus.CREATED, ShipmentStatus.FAILED, ShipmentStatus.UNKNOWN}
    ),
    ShipmentStatus.UNKNOWN: frozenset({ShipmentStatus.CREATED, ShipmentStatus.CREATING}),
    # A failed attempt may be retried when the same request is submitted again,
    # or cancelled without touching the carrier.
    ShipmentStatus.FAILED: frozenset({ShipmentStatus.CREATING, ShipmentStatus.CANCELLED}),
    ShipmentStatus.CREATED: frozenset({ShipmentStatus.CANCELLED}),
    ShipmentStatus.CANCELLED: frozenset(),
}


class InvalidTransition(Exception):
    """Raised when a shipment is moved to a status the state machine does not allow."""


def transition(shipment: Shipment, to: ShipmentStatus) -> None:
    """Move ``shipment`` to ``to`` or raise :class:`InvalidTransition`."""
    current = ShipmentStatus(shipment.status)
    if to not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransition(
            f"shipment {shipment.id}: invalid transition {current.value} -> {to.value}"
        )
    shipment.status = to
