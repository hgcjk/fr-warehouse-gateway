"""Shipment state machine transitions (ADR 0002)."""

import pytest

from app.models.shipment import Shipment, ShipmentStatus
from app.shipping.state_machine import ALLOWED_TRANSITIONS, InvalidTransition, transition

LEGAL = {
    (ShipmentStatus.PENDING, ShipmentStatus.CREATING),
    (ShipmentStatus.CREATING, ShipmentStatus.CREATED),
    (ShipmentStatus.CREATING, ShipmentStatus.FAILED),
    (ShipmentStatus.CREATING, ShipmentStatus.UNKNOWN),
    (ShipmentStatus.UNKNOWN, ShipmentStatus.CREATED),
    (ShipmentStatus.UNKNOWN, ShipmentStatus.CREATING),
    (ShipmentStatus.FAILED, ShipmentStatus.CREATING),
    (ShipmentStatus.FAILED, ShipmentStatus.CANCELLED),
    (ShipmentStatus.CREATED, ShipmentStatus.CANCELLED),
}


@pytest.mark.parametrize("source", list(ShipmentStatus), ids=str)
@pytest.mark.parametrize("target", list(ShipmentStatus), ids=str)
def test_every_transition_pair(source, target):
    shipment = Shipment(id=1, status=source)
    if (source, target) in LEGAL:
        transition(shipment, target)
        assert shipment.status == target
    else:
        with pytest.raises(InvalidTransition):
            transition(shipment, target)
        assert ShipmentStatus(shipment.status) is source


def test_created_only_goes_to_cancelled():
    assert ALLOWED_TRANSITIONS[ShipmentStatus.CREATED] == frozenset(
        {ShipmentStatus.CANCELLED}
    )


def test_cancelled_is_terminal():
    assert ALLOWED_TRANSITIONS[ShipmentStatus.CANCELLED] == frozenset()
