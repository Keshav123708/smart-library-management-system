"""Admin analytics (report Sections 1.1, 1.9, 4.3).

Aggregation is done in Python over a bounded window rather than with
database date functions, so the same code works on MySQL (which needs time
zone tables loaded for CONVERT_TZ) and SQLite without extra setup.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.conf import settings
from django.db.models import Count
from django.utils import timezone

from . import forecast, services
from .models import Booking, ScanLog, SchedulerHeartbeat, Waitlist, Zone

WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
MAX_RANGE_DAYS = 366


@dataclass(frozen=True)
class DateRange:
    start: date
    end: date  # inclusive

    @property
    def days(self):
        return (self.end - self.start).days + 1

    @property
    def start_dt(self):
        return timezone.make_aware(datetime.combine(self.start, datetime.min.time()))

    @property
    def end_dt(self):
        return timezone.make_aware(datetime.combine(self.end + timedelta(days=1), datetime.min.time()))

    def as_dict(self):
        return {'from': self.start.isoformat(), 'to': self.end.isoformat(), 'days': self.days}


def parse_range(params, default_days=28):
    """``?from=YYYY-MM-DD&to=YYYY-MM-DD`` (local dates, inclusive). Raises ValueError."""
    today = timezone.localdate()
    end = date.fromisoformat(params['to']) if params.get('to') else today
    start = date.fromisoformat(params['from']) if params.get('from') else end - timedelta(days=default_days - 1)
    if start > end:
        raise ValueError('"from" must be on or before "to".')
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f'Pick a range of at most {MAX_RANGE_DAYS} days.')
    return DateRange(start, end)


# --------------------------------------------------------------------------
# Live
# --------------------------------------------------------------------------
def occupancy_snapshot(now=None):
    now = now or timezone.now()
    seats = list(services.seats_with_status())
    totals = Counter()
    per_zone = defaultdict(Counter)
    for seat in seats:
        status = services.status_of(seat, now)
        totals[status] += 1
        per_zone[seat.zone_id][status] += 1
        per_zone[seat.zone_id]['total'] += 1

    zones = []
    for zone in Zone.objects.all():
        counts = per_zone.get(zone.code, Counter())
        in_service = counts['total'] - counts['unavailable']
        occupied = counts['pending'] + counts['active']
        zones.append({
            'code': zone.code, 'name': zone.name, 'total': counts['total'],
            'in_service': in_service, 'pending': counts['pending'], 'active': counts['active'],
            'free': counts['free'] + counts['released'], 'unavailable': counts['unavailable'],
            'utilisation_pct': round(100 * occupied / in_service) if in_service else 0,
        })

    in_service = len(seats) - totals['unavailable']
    occupied = totals['pending'] + totals['active']
    return {
        'total_seats': len(seats), 'in_service': in_service,
        'free': totals['free'] + totals['released'], 'pending': totals['pending'],
        'active': totals['active'], 'unavailable': totals['unavailable'],
        'utilisation_pct': round(100 * occupied / in_service) if in_service else 0,
    }, zones


def live_waitlist():
    entries = (Waitlist.objects.filter(status=Waitlist.Status.WAITING)
               .select_related('student', 'zone').order_by('joined_at'))
    return [{
        'id': entry.pk, 'position': position, 'roll_no': entry.student_id, 'name': entry.student.name,
        'zone': entry.zone.name if entry.zone else 'Any zone', 'joined_at': entry.joined_at.isoformat(),
    } for position, entry in enumerate(entries, start=1)]


def recent_scans(limit=25):
    logs = ScanLog.objects.select_related('booking', 'student').order_by('-scanned_at')[:limit]
    return [{
        'id': log.pk, 'event': log.event, 'result': log.result, 'reason': log.reason,
        'seat_id': log.booking.seat_id if log.booking else None,
        'roll_no': log.student_id, 'name': log.student.name if log.student else None,
        'scanned_at': log.scanned_at.isoformat(),
    } for log in logs]


def anomalies(now=None):
    """Students with repeated rejected scans — possible QR sharing (Table 4)."""
    now = now or timezone.now()
    cfg = settings.SLMS
    since = now - timedelta(minutes=cfg['ANOMALY_WINDOW_MINUTES'])
    rows = (ScanLog.objects.filter(result=ScanLog.Result.REJECTED, scanned_at__gte=since,
                                   student__isnull=False)
            .values('student_id', 'student__name').annotate(rejected=Count('id'))
            .filter(rejected__gte=cfg['ANOMALY_REJECTS']).order_by('-rejected'))
    return [{'roll_no': r['student_id'], 'name': r['student__name'], 'rejected_scans': r['rejected']}
            for r in rows]


def scheduler_health(now=None):
    now = now or timezone.now()
    beats = {b.job: b for b in SchedulerHeartbeat.objects.all()}
    beat = beats.get('sweep')
    interval = settings.SLMS['SWEEP_INTERVAL_SECONDS']
    jobs = {job: {'last_run_at': b.last_run_at.isoformat(), 'error': b.last_error} for job, b in beats.items()}
    if beat is None:
        return {'healthy': False, 'last_run_at': None, 'message': 'Scheduler has not run yet.', 'jobs': jobs}
    age = (now - beat.last_run_at).total_seconds()
    healthy = age <= max(60, interval * 4) and not beat.last_error
    return {
        'healthy': healthy, 'last_run_at': beat.last_run_at.isoformat(),
        'seconds_since_run': round(age), 'last_released': beat.last_released, 'jobs': jobs,
        'message': beat.last_error or ('OK' if healthy else 'Scheduler heartbeat is stale.'),
    }


def active_sessions(limit=300):
    bookings = (Booking.objects.filter(status__in=Booking.OPEN_STATUSES)
                .select_related('student', 'seat__zone').order_by('created_at')[:limit])
    return [{
        'booking_id': b.pk, 'seat_id': b.seat_id, 'zone': b.seat.zone.name, 'roll_no': b.student_id,
        'name': b.student.name, 'status': b.status, 'created_at': b.created_at.isoformat(),
        'entry_deadline': b.entry_deadline.isoformat(),
        'checked_in_at': b.checked_in_at.isoformat() if b.checked_in_at else None,
    } for b in bookings]


# --------------------------------------------------------------------------
# Date range
# --------------------------------------------------------------------------
def _bookings_in(rng):
    return Booking.objects.filter(created_at__gte=rng.start_dt, created_at__lt=rng.end_dt)


def period_stats(rng):
    bookings = _bookings_in(rng)
    by_reason = {row['end_reason']: row['n'] for row in bookings.values('end_reason').annotate(n=Count('id'))}
    total = sum(by_reason.values())
    no_shows = by_reason.get(Booking.EndReason.QR_EXPIRED, 0)
    stays = [(ended - checked).total_seconds() / 60 for ended, checked in bookings.filter(
        checked_in_at__isnull=False, ended_at__isnull=False).values_list('ended_at', 'checked_in_at')]
    zone_minutes = Counter()
    for zone, ended, checked in bookings.filter(checked_in_at__isnull=False, ended_at__isnull=False
                                                ).values_list('seat__zone__name', 'ended_at', 'checked_in_at'):
        zone_minutes[zone] += (ended - checked).total_seconds() / 60
    return {
        'bookings': total,
        'check_ins': bookings.filter(checked_in_at__isnull=False).count(),
        'no_shows': no_shows,
        'no_show_rate_pct': round(100 * no_shows / total) if total else 0,
        'cancelled': by_reason.get(Booking.EndReason.CANCELLED, 0),
        'auto_closed': by_reason.get(Booking.EndReason.SESSION_TIMEOUT, 0),
        'unique_students': bookings.values('student').distinct().count(),
        'avg_session_minutes': round(sum(stays) / len(stays)) if stays else None,
        'seat_hours': round(sum(stays) / 60),
        'waitlist_joins': Waitlist.objects.filter(joined_at__gte=rng.start_dt, joined_at__lt=rng.end_dt).count(),
        'busiest_zone': zone_minutes.most_common(1)[0][0] if zone_minutes else None,
    }


def today_stats(now=None):
    today = timezone.localdate(now or timezone.now())
    return period_stats(DateRange(today, today))


def daily_series(rng):
    counts = defaultdict(Counter)
    for created, reason, checked in _bookings_in(rng).values_list('created_at', 'end_reason', 'checked_in_at'):
        day = timezone.localtime(created).date()
        counts[day]['bookings'] += 1
        if checked:
            counts[day]['check_ins'] += 1
        if reason == Booking.EndReason.QR_EXPIRED:
            counts[day]['no_shows'] += 1
    series, day = [], rng.start
    while day <= rng.end:
        c = counts.get(day, Counter())
        series.append({'date': day.isoformat(), 'bookings': c['bookings'], 'check_ins': c['check_ins'],
                       'no_shows': c['no_shows']})
        day += timedelta(days=1)
    return series


def peak_hour_heatmap(rng):
    """Accepted entry scans bucketed by weekday × hour (local time)."""
    grid = [[0] * 24 for _ in WEEKDAYS]
    stamps = ScanLog.objects.filter(
        event=ScanLog.Event.ENTRY, result=ScanLog.Result.ACCEPTED,
        scanned_at__gte=rng.start_dt, scanned_at__lt=rng.end_dt,
    ).values_list('scanned_at', flat=True).iterator()
    for stamp in stamps:
        local = timezone.localtime(stamp)
        grid[local.weekday()][local.hour] += 1
    peak = max(((d, h, grid[d][h]) for d in range(7) for h in range(24)), key=lambda x: x[2])
    return {
        'days': rng.days, 'weekdays': WEEKDAYS, 'grid': grid, 'max': peak[2],
        'peak': {'weekday': WEEKDAYS[peak[0]], 'hour': peak[1], 'entries': peak[2]} if peak[2] else None,
    }


def zone_utilisation(rng):
    """Average hourly utilisation per zone over opening hours in the range."""
    end = min(rng.end, timezone.localdate())
    if end < rng.start:
        return []
    util = forecast.hourly_utilisation(rng.start, end)
    sums, counts, peaks = Counter(), Counter(), {}
    for (_, zone, _), value in util.items():
        sums[zone] += value
        counts[zone] += 1
        peaks[zone] = max(peaks.get(zone, 0), value)
    names = dict(Zone.objects.values_list('code', 'name'))
    return [{'code': z, 'name': names.get(z, z), 'avg_pct': round(sums[z] / counts[z], 1),
             'peak_pct': round(peaks[z], 1)} for z in sorted(sums)]


def waitlist_trend(rng):
    counts = Counter(
        timezone.localtime(ts).date()
        for ts in Waitlist.objects.filter(joined_at__gte=rng.start_dt, joined_at__lt=rng.end_dt)
        .values_list('joined_at', flat=True)
    )
    series, day = [], rng.start
    while day <= rng.end:
        series.append({'date': day.isoformat(), 'joins': counts.get(day, 0)})
        day += timedelta(days=1)
    return series


def dashboard(rng=None, now=None):
    now = now or timezone.now()
    rng = rng or parse_range({})
    summary, zones = occupancy_snapshot(now)
    return {
        'generated_at': now.isoformat(),
        'range': rng.as_dict(),
        'summary': summary,
        'today': today_stats(now),
        'zones': zones,
        'period': period_stats(rng),
        'daily': daily_series(rng),
        'zone_utilisation': zone_utilisation(rng),
        'heatmap': peak_hour_heatmap(rng),
        'waitlist': live_waitlist(),
        'waitlist_trend': waitlist_trend(rng),
        'recent_scans': recent_scans(),
        'active_sessions': active_sessions(),
        'anomalies': anomalies(now),
        'scheduler': scheduler_health(now),
        'forecast_model': forecast.model_summary(),
    }
