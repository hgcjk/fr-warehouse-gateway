"""Alert deduplication: one row per (shipment, alert type).

A rule that becomes true opens an alert; it stays open while the condition
holds, is resolved when the condition disappears and is re-opened (same row) if
the condition comes back. The caller owns the transaction.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import Alert, Shipment, ShipmentStatus, TrackingEvent
from app.tracking.rules import AlertType, ShipmentSnapshot, evaluate

_OPEN = "open"
_RESOLVED = "resolved"
# A hand-resolved alert gets this prefix and is never re-opened automatically.
MANUAL_CLOSE_PREFIX = "[手动关闭] "


@dataclass(frozen=True)
class AlertChange:
    """One state transition produced by :func:`sync_alerts`."""

    shipment_id: int
    alert_type: AlertType
    change: Literal["opened", "reopened", "resolved"]


def load_snapshot(session: Session, shipment_id: int) -> ShipmentSnapshot | None:
    """Build the rules snapshot for one shipment (latest event by ``occurred_at``)."""
    shipment = session.get(Shipment, shipment_id)
    if shipment is None or shipment.status == ShipmentStatus.CANCELLED.value:
        # A cancelled shipment is no longer evaluated; its alerts were closed by
        # the cancel transaction (ADR 0006).
        return None
    last_event = session.scalar(
        select(TrackingEvent)
        .where(TrackingEvent.shipment_id == shipment_id)
        .order_by(TrackingEvent.occurred_at.desc(), TrackingEvent.id.desc())
        .limit(1)
    )
    return ShipmentSnapshot(
        shipment_id=shipment.id,
        tracking_status=shipment.tracking_status,
        last_event_at=last_event.occurred_at if last_event is not None else None,
        last_event_label=last_event.label if last_event is not None else "",
        created_at=shipment.created_at,
    )


def _existing_alert(session: Session, shipment_id: int, alert_type: AlertType) -> Alert | None:
    return session.scalar(
        select(Alert).where(
            Alert.shipment_id == shipment_id,
            Alert.alert_type == alert_type.value,
        )
    )


def sync_alerts(
    session: Session,
    snapshot: ShipmentSnapshot,
    results: dict[AlertType, str | None],
    now: datetime,
) -> list[AlertChange]:
    """Apply the rule results to the ``alerts`` table; never commits.

    ``ON CONFLICT DO NOTHING`` keeps two concurrent evaluations from inserting the
    same (shipment, alert type) twice.
    """
    changes: list[AlertChange] = []
    for alert_type in AlertType:
        detail = results.get(alert_type)
        alert = _existing_alert(session, snapshot.shipment_id, alert_type)

        if detail is not None:
            if alert is None:
                statement = (
                    pg_insert(Alert)
                    .values(
                        shipment_id=snapshot.shipment_id,
                        alert_type=alert_type.value,
                        state=_OPEN,
                        detail=detail,
                        opened_at=now,
                        resolved_at=None,
                    )
                    .on_conflict_do_nothing()
                    .returning(Alert.id)
                )
                inserted = session.execute(statement).scalar_one_or_none()
                if inserted is not None:
                    changes.append(
                        AlertChange(snapshot.shipment_id, alert_type, "opened")
                    )
                else:
                    # Lost a race against another evaluator: keep the row as is.
                    alert = _existing_alert(session, snapshot.shipment_id, alert_type)
                    if alert is not None and alert.state == _OPEN:
                        alert.detail = detail
                continue

            if alert.state == _RESOLVED and alert.detail.startswith(MANUAL_CLOSE_PREFIX):
                # A human closed it: keep it closed even if the rule still holds.
                continue

            alert.detail = detail
            if alert.state == _RESOLVED:
                alert.state = _OPEN
                alert.opened_at = now
                alert.resolved_at = None
                changes.append(AlertChange(snapshot.shipment_id, alert_type, "reopened"))
            continue

        if alert is not None and alert.state == _OPEN:
            alert.state = _RESOLVED
            alert.resolved_at = now
            changes.append(AlertChange(snapshot.shipment_id, alert_type, "resolved"))

    return changes


class AlertEvaluator:
    """Re-evaluate every created shipment; one transaction per shipment."""

    def __init__(
        self,
        session_factory,
        *,
        stale_business_days: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.session_factory = session_factory
        self.stale_business_days = stale_business_days
        self.clock = clock

    def run_once(self) -> list[AlertChange]:
        now = self.clock()
        with self.session_factory() as session:
            shipment_ids = session.scalars(
                select(Shipment.id).where(Shipment.status == ShipmentStatus.CREATED.value)
            ).all()

        changes: list[AlertChange] = []
        for shipment_id in shipment_ids:
            with self.session_factory() as session:
                snapshot = load_snapshot(session, shipment_id)
                if snapshot is None:
                    continue
                results = evaluate(
                    snapshot, now, stale_business_days=self.stale_business_days
                )
                changes.extend(sync_alerts(session, snapshot, results, now))
                session.commit()
        return changes
