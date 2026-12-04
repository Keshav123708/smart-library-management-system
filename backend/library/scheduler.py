
import logging
from datetime import timedelta

from django.conf import settings
from django.db import close_old_connections, connection
from django.utils import timezone

logger = logging.getLogger('slms.scheduler')
JOB_ID = 'sweep'


def _refresh_connection():
    # Drop stale DB connections between runs (the scheduler is long-lived),
    # but never inside an open transaction (e.g. when called from tests).
    if not connection.in_atomic_block:
        close_old_connections()


def _run(job, func):
    from .models import SchedulerHeartbeat

    _refresh_connection()
    result, error = 0, ''
    try:
        result = func() or 0
        if not isinstance(result, int):
            result = 1
    except Exception as exc:  # noqa: BLE001 — keep the scheduler alive, surface the error
        logger.exception('Job %s failed', job)
        error = str(exc)[:300]
    try:
        SchedulerHeartbeat.objects.update_or_create(
            job=job, defaults={'last_run_at': timezone.now(), 'last_released': result, 'last_error': error})
    finally:
        _refresh_connection()
    return result


def run_sweep_job():
    from .services import sweep

    released = _run(JOB_ID, sweep)
    if released:
        logger.info('Sweep released %s booking(s)', released)
    return released


def run_notify_job():
    from .notifications import retry_undelivered

    return _run('notify', retry_undelivered)


def run_forecast_job():
    from .forecast import train_if_due

    return _run('forecast', train_if_due)


def run_forecast_bootstrap():
    from .forecast import train_if_missing

    return _run('forecast', train_if_missing)


def add_jobs(scheduler):
    cfg = settings.SLMS
    now = timezone.now()
    scheduler.add_job(run_sweep_job, 'interval', seconds=cfg['SWEEP_INTERVAL_SECONDS'], id=JOB_ID,
                      replace_existing=True, max_instances=1, coalesce=True, next_run_time=now)
    scheduler.add_job(run_notify_job, 'interval', seconds=30, id='notify', replace_existing=True,
                      max_instances=1, coalesce=True)
    scheduler.add_job(run_forecast_job, 'cron', hour=cfg['FORECAST_RETRAIN_HOUR'], minute=7,
                      id='forecast', replace_existing=True, max_instances=1, coalesce=True)
    scheduler.add_job(run_forecast_bootstrap, 'date', run_date=now + timedelta(seconds=20),
                      id='forecast-bootstrap', replace_existing=True)
    return scheduler


_background = None


def start_background():
    global _background
    if _background is not None:
        return _background
    from apscheduler.schedulers.background import BackgroundScheduler

    _background = add_jobs(BackgroundScheduler(timezone=settings.TIME_ZONE))
    _background.start()
    logger.info('In-process scheduler started (sweep every %ss)', settings.SLMS['SWEEP_INTERVAL_SECONDS'])
    return _background
