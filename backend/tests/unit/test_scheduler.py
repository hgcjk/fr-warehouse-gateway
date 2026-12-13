"""Scheduler wiring: the demo reset job is opt-in and runs at the configured hour."""

from __future__ import annotations

from app.jobs.scheduler import build_scheduler


class NoopJob:
    def run_once(self) -> None:
        return None


def job_ids(scheduler) -> set[str]:
    return {job.id for job in scheduler.get_jobs()}


def test_demo_reset_job_is_absent_by_default() -> None:
    scheduler = build_scheduler(NoopJob(), NoopJob())

    assert job_ids(scheduler) == {"tracking_poll", "alert_evaluation"}


def test_demo_reset_job_is_added_when_enabled() -> None:
    scheduler = build_scheduler(
        NoopJob(), NoopJob(), demo_daily_reset=True, demo_reset_hour=3
    )

    jobs = {job.id: job for job in scheduler.get_jobs()}
    assert set(jobs) == {"tracking_poll", "alert_evaluation", "demo_daily_reset"}
    trigger = jobs["demo_daily_reset"].trigger
    assert "hour='3'" in str(trigger)
    assert "minute='0'" in str(trigger)
    assert str(trigger.timezone) == "Europe/Paris"
