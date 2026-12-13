"""APScheduler wiring for tracking polls and alert re-evaluation (module 4).

The scheduler is opt-in (``ENABLE_SCHEDULER``) so tests and the API process do not
start background work unless asked. Polls run every 10 minutes; the hourly alert
sweep catches shipments whose last event is old (polling alone never "sees" the
absence of an event). Jobs never overlap and skip missed runs instead of piling
them up.
"""

from __future__ import annotations

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.tracking.alerts import AlertEvaluator
from app.tracking.poller import TrackingPoller

POLL_INTERVAL_MINUTES = 10
ALERT_INTERVAL_HOURS = 1


def build_scheduler(
    poller: TrackingPoller, evaluator: AlertEvaluator
) -> BackgroundScheduler:
    scheduler = BackgroundScheduler()
    scheduler.add_job(
        poller.run_once,
        trigger=IntervalTrigger(minutes=POLL_INTERVAL_MINUTES),
        id="tracking_poll",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )
    scheduler.add_job(
        evaluator.run_once,
        trigger=IntervalTrigger(hours=ALERT_INTERVAL_HOURS),
        id="alert_evaluation",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )
    return scheduler
