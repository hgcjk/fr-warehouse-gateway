"""Tracking poller: in-transit parcels are polled often, final ones never.

Polling frequency depends on the last unified status. Each shipment is fetched
and committed separately so one carrier error cannot roll back the others; a
failed shipment still gets ``last_polled_at`` updated to avoid retrying it on
every run.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.carriers.errors import CarrierError
from app.carriers.laposte_suivi import LaPosteSuiviClient, SuiviResult
from app.models import Shipment, ShipmentStatus, TrackingEvent
from app.tracking.alerts import load_snapshot, sync_alerts
from app.tracking.rules import evaluate
from app.tracking.status_map import FINAL_STATUSES, TrackingStatus

logger = logging.getLogger(__name__)

URGENT_STATUSES = {
    TrackingStatus.OUT_FOR_DELIVERY,
    TrackingStatus.AWAITING_PICKUP,
    TrackingStatus.DELIVERY_FAILED,
    TrackingStatus.EXCEPTION,
}
URGENT_INTERVAL = timedelta(hours=1)
DEFAULT_INTERVAL = timedelta(hours=3)
_FINAL_VALUES = tuple(status.value for status in FINAL_STATUSES)


@dataclass(frozen=True)
class PollStats:
    checked: int
    new_events: int
    errors: int


def _as_utc(value: datetime) -> datetime:
    """Normalize a possibly-naive timestamp coming from a database row."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def due_for_poll(
    tracking_status: str | None, last_polled_at: datetime | None, now: datetime
) -> bool:
    """Whether a shipment should be polled now.

    Never polled -> yes; final status -> no; delivery exceptions once an hour;
    every other in-transit status every three hours.
    """
    if tracking_status in FINAL_STATUSES:
        return False
    if last_polled_at is None:
        return True
    interval = URGENT_INTERVAL if tracking_status in URGENT_STATUSES else DEFAULT_INTERVAL
    return _as_utc(now) - _as_utc(last_polled_at) >= interval


class TrackingPoller:
    """Poll due shipments once per call (the scheduler calls this every 10 min)."""

    def __init__(
        self,
        session_factory,
        client: LaPosteSuiviClient,
        *,
        batch_size: int = 50,
        stale_business_days: int = 3,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.session_factory = session_factory
        self.client = client
        self.batch_size = batch_size
        self.stale_business_days = stale_business_days
        self.clock = clock

    def run_once(self) -> PollStats:
        now = self.clock()
        with self.session_factory() as session:
            candidates = session.execute(
                select(
                    Shipment.id,
                    Shipment.tracking_number,
                    Shipment.tracking_status,
                    Shipment.last_polled_at,
                )
                .where(
                    Shipment.status == ShipmentStatus.CREATED.value,
                    Shipment.tracking_number.is_not(None),
                    or_(
                        Shipment.tracking_status.is_(None),
                        Shipment.tracking_status.not_in(_FINAL_VALUES),
                    ),
                )
                .order_by(Shipment.last_polled_at.asc().nulls_first())
                .limit(self.batch_size)
            ).all()

        checked = new_events = errors = 0
        for shipment_id, tracking_number, tracking_status, last_polled_at in candidates:
            if not due_for_poll(tracking_status, last_polled_at, now):
                continue

            checked += 1
            try:
                new_events += self.poll_one(shipment_id, now)
            except CarrierError as exc:
                errors += 1
                logger.warning(
                    "tracking poll failed for shipment %s (%s): %s",
                    shipment_id,
                    tracking_number,
                    exc,
                )
                self._mark_polled(shipment_id, now)

        return PollStats(checked=checked, new_events=new_events, errors=errors)

    def poll_one(self, shipment_id: int, now: datetime) -> int:
        """Fetch, store and evaluate one shipment; return the number of new events.

        Carrier errors propagate to the caller: the polling loop records them and
        marks the shipment as polled, while the manual refresh endpoint turns them
        into an HTTP error without changing the cadence of the background poll.
        """
        with self.session_factory() as session:
            shipment = session.get(Shipment, shipment_id)
            # Cancelled (and any other non-created) shipments are never polled: a
            # cancelled label may not even exist at the carrier any more (ADR 0006).
            if (
                shipment is None
                or shipment.status != ShipmentStatus.CREATED.value
                or not shipment.tracking_number
            ):
                return 0
            tracking_number = shipment.tracking_number

        result = self.client.track(tracking_number)
        return self._store(shipment_id, result, now)

    def _mark_polled(self, shipment_id: int, polled_at: datetime) -> None:
        with self.session_factory() as session:
            shipment = session.get(Shipment, shipment_id)
            if shipment is not None:
                shipment.last_polled_at = polled_at
            session.commit()

    def _store(self, shipment_id: int, result: SuiviResult, polled_at: datetime) -> int:
        inserted = 0
        with self.session_factory() as session:
            for event in result.events:
                stmt = (
                    pg_insert(TrackingEvent)
                    .values(
                        shipment_id=shipment_id,
                        occurred_at=event.occurred_at,
                        carrier_code=event.code,
                        status=event.status.value,
                        label=event.label,
                    )
                    .on_conflict_do_nothing(
                        index_elements=["shipment_id", "occurred_at", "carrier_code"]
                    )
                )
                inserted += int(
                    session.execute(stmt.returning(TrackingEvent.id)).scalar_one_or_none()
                    is not None
                )

            shipment = session.get(Shipment, shipment_id)
            if shipment is not None:
                if result.events:
                    shipment.tracking_status = result.events[-1].status.value
                shipment.last_polled_at = polled_at
                # Alerts follow the fresh events in the same transaction, so a
                # delivery failure shows up as soon as the poll sees it.
                snapshot = load_snapshot(session, shipment_id)
                if snapshot is not None:
                    results = evaluate(
                        snapshot,
                        polled_at,
                        stale_business_days=self.stale_business_days,
                    )
                    sync_alerts(session, snapshot, results, polled_at)
            session.commit()
        return inserted
