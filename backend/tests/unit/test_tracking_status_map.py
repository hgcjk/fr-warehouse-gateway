"""La Poste Suivi event-code to unified-status mapping."""

import logging

import pytest

from app.tracking.status_map import (
    FINAL_STATUSES,
    LAPOSTE_CODES,
    TrackingStatus,
    map_laposte,
)

EXPECTED = {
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


@pytest.mark.parametrize(("code", "status"), EXPECTED.items())
def test_each_documented_code_maps_to_its_status(code, status):
    assert map_laposte(code) is status
    assert LAPOSTE_CODES[code] is status


def test_code_table_has_exactly_the_documented_codes():
    assert set(LAPOSTE_CODES) == set(EXPECTED)


def test_unknown_code_becomes_exception_and_logs_a_warning(caplog, monkeypatch):
    # Alembic's fileConfig (run by the pg fixtures in this suite) disables
    # pre-existing loggers; re-enable ours so caplog sees the warning.
    monkeypatch.setattr(logging.getLogger("app.tracking.status_map"), "disabled", False)
    with caplog.at_level(logging.WARNING, logger="app.tracking.status_map"):
        assert map_laposte("ZZ9") is TrackingStatus.EXCEPTION
    assert "ZZ9" in caplog.text


def test_final_statuses_are_delivered_and_returned_only():
    assert FINAL_STATUSES == {TrackingStatus.DELIVERED, TrackingStatus.RETURNED}
