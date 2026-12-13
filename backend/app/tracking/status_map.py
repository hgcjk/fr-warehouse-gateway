"""Map carrier tracking codes to our unified status (module 4).

La Poste Suivi v2 event codes are documented in
``fixtures/carriers/laposte_suivi/README.md``. Business code only looks at
:class:`TrackingStatus`; unknown codes are treated as an exception instead of
failing the whole poll.
"""

from __future__ import annotations

import logging
from enum import StrEnum

logger = logging.getLogger(__name__)


class TrackingStatus(StrEnum):
    """Unified parcel status across carriers."""

    LABEL_CREATED = "label_created"
    PICKED_UP = "picked_up"
    IN_TRANSIT = "in_transit"
    CUSTOMS = "customs"
    OUT_FOR_DELIVERY = "out_for_delivery"
    AWAITING_PICKUP = "awaiting_pickup"
    DELIVERY_FAILED = "delivery_failed"
    EXCEPTION = "exception"
    RETURNING = "returning"
    RETURNED = "returned"
    DELIVERED = "delivered"


FINAL_STATUSES = {TrackingStatus.DELIVERED, TrackingStatus.RETURNED}


LAPOSTE_CODES: dict[str, TrackingStatus] = {
    "DR1": TrackingStatus.LABEL_CREATED,
    "PC1": TrackingStatus.PICKED_UP,
    "PC2": TrackingStatus.PICKED_UP,
    "ET1": TrackingStatus.IN_TRANSIT,
    "ET2": TrackingStatus.IN_TRANSIT,
    "ET3": TrackingStatus.IN_TRANSIT,
    "ET4": TrackingStatus.IN_TRANSIT,
    "EP1": TrackingStatus.IN_TRANSIT,
    "DO1": TrackingStatus.CUSTOMS,
    "DO2": TrackingStatus.CUSTOMS,
    "DO3": TrackingStatus.CUSTOMS,
    "MD2": TrackingStatus.OUT_FOR_DELIVERY,
    "AG1": TrackingStatus.AWAITING_PICKUP,
    "ND1": TrackingStatus.DELIVERY_FAILED,
    "PB1": TrackingStatus.EXCEPTION,
    "PB2": TrackingStatus.EXCEPTION,
    "RE1": TrackingStatus.RETURNING,
    "DI1": TrackingStatus.DELIVERED,
    "DI2": TrackingStatus.RETURNED,
}


def map_laposte(code: str) -> TrackingStatus:
    """Return the unified status for a La Poste event code.

    An unknown code does not raise: the parcel is flagged as an exception so the
    rest of its events can still be stored (the raw code is kept as well).
    """
    try:
        return LAPOSTE_CODES[code]
    except KeyError:
        logger.warning("unknown La Poste Suivi event code %r; mapping to exception", code)
        return TrackingStatus.EXCEPTION
