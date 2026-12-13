"""APScheduler wiring for tracking polls, alert re-evaluation and the demo reset.

The scheduler is opt-in (``ENABLE_SCHEDULER``) so tests and the API process do not
start background work unless asked. Polls run every 10 minutes; the hourly alert
sweep catches shipments whose last event is old (polling alone never "sees" the
absence of an event). Jobs never overlap and skip missed runs instead of piling
them up. The optional daily demo reset runs at ``DEMO_RESET_HOUR`` Europe/Paris.
"""

from __future__ import annotations

import logging
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.tracking.alerts import AlertEvaluator
from app.tracking.poller import TrackingPoller

POLL_INTERVAL_MINUTES = 10
ALERT_INTERVAL_HOURS = 1
DEMO_RESET_TIMEZONE = ZoneInfo("Europe/Paris")

logger = logging.getLogger(__name__)


def _reset_demo_data() -> None:
    from app.db.session import SessionLocal
    from scripts.reset_demo import reset

    try:
        reset(SessionLocal, with_shipments=True)
    except Exception:
        logger.exception("demo_daily_reset failed")


def build_scheduler(
    poller: TrackingPoller,
    evaluator: AlertEvaluator,
    *,
    demo_daily_reset: bool = False,
    demo_reset_hour: int = 4,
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
    if demo_daily_reset:
        scheduler.add_job(
            _reset_demo_data,
            trigger=CronTrigger(hour=demo_reset_hour, minute=0, timezone=DEMO_RESET_TIMEZONE),
            id="demo_daily_reset",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
    return scheduler
