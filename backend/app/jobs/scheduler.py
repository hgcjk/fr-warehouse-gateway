"""APScheduler wiring for the tracking poll (module 4).

The scheduler is opt-in (``ENABLE_SCHEDULER``) so tests and the API process do not
start background work unless asked. Runs every 10 minutes, never overlapping and
skipping missed runs instead of piling them up.
"""

from __future__ import annotations

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.tracking.poller import TrackingPoller

POLL_INTERVAL_MINUTES = 10


def build_scheduler(poller: TrackingPoller) -> BackgroundScheduler:
    scheduler = BackgroundScheduler()
    scheduler.add_job(
        poller.run_once,
        trigger=IntervalTrigger(minutes=POLL_INTERVAL_MINUTES),
        id="tracking_poll",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )
    return scheduler
