"""AI daily brief for library administrators.

Collects the numbers an admin would scan on the dashboard and turns them
into a headline, a few insights and recommended actions. Cached for 15
minutes; a deterministic template is used when AI is unavailable.
"""
from datetime import timedelta

from django.core.cache import cache
from django.db.models import Count
from django.utils import timezone

from library import analytics
from library.models import Seat

from . import llm
from .models import IssueReport
from .recommender import cached_forecast

CACHE_SECONDS = 15 * 60
TODAY_KEYS = ('bookings', 'check_ins', 'no_shows', 'no_show_rate_pct', 'unique_students')
WEEK_KEYS = ('bookings', 'no_show_rate_pct', 'unique_students', 'avg_session_minutes', 'waitlist_joins',
             'busiest_zone')


def collect_facts(now=None):
    now = now or timezone.now()
    today = timezone.localdate(now)
    summary, zones = analytics.occupancy_snapshot(now)
    week = analytics.period_stats(analytics.DateRange(today - timedelta(days=6), today))
    prev = analytics.period_stats(analytics.DateRange(today - timedelta(days=13), today - timedelta(days=7)))
    hour = timezone.localtime(now).hour
    peaks = []
    for z in cached_forecast(now).get('zones', []):
        upcoming = [p for p in z['hours'] if p['hour'] > hour]
        if upcoming:
            top = max(upcoming, key=lambda p: p['predicted_pct'])
            peaks.append({'zone': z['name'], 'hour': top['hour'], 'predicted_pct': top['predicted_pct']})
    open_issues = IssueReport.objects.exclude(status=IssueReport.Status.RESOLVED)
    by_priority = dict(open_issues.values_list('priority').annotate(n=Count('id')))
    top_issue_seats = list(open_issues.filter(seat__isnull=False).values('seat_id')
                           .annotate(n=Count('id')).order_by('-n')[:3])
    today_stats = analytics.today_stats(now)
    return {
        'now_local': timezone.localtime(now).strftime('%a %d %b, %H:%M'),
        'live': {'utilisation_pct': summary['utilisation_pct'], 'free': summary['free'],
                 'active': summary['active'], 'pending': summary['pending'],
                 'out_of_service': summary['unavailable']},
        'zones_live': [{'zone': z['name'], 'utilisation_pct': z['utilisation_pct'], 'free': z['free']}
                       for z in zones],
        'today': {k: today_stats[k] for k in TODAY_KEYS},
        'last_7_days': {k: week[k] for k in WEEK_KEYS},
        'previous_7_days': {k: prev[k] for k in ('bookings', 'no_show_rate_pct', 'unique_students')},
        'forecast_peaks_rest_of_today': peaks,
        'waitlist_now': len(analytics.live_waitlist()),
        'qr_sharing_alerts': len(analytics.anomalies(now)),
        'open_issues': {'high': by_priority.get('high', 0), 'medium': by_priority.get('medium', 0),
                        'low': by_priority.get('low', 0)},
        'seats_with_open_issues': [f"{r['seat_id']} ({r['n']})" for r in top_issue_seats],
        'seats_out_of_service': Seat.objects.filter(is_active=False).count(),
        'scheduler_healthy': analytics.scheduler_health(now)['healthy'],
    }


def _pct_change(new, old):
    if not old:
        return None
    return round(100 * (new - old) / old)


def rule_brief(f):
    insights, actions = [], []
    live = f['live']
    busiest = max(f['zones_live'], key=lambda z: z['utilisation_pct']) if f['zones_live'] else None
    headline = f"Library is {live['utilisation_pct']}% full right now with {live['free']} seats free."
    if busiest:
        insights.append(f"{busiest['zone']} is the busiest zone at {busiest['utilisation_pct']}% "
                        f"({busiest['free']} seats free).")
    change = _pct_change(f['last_7_days']['bookings'], f['previous_7_days']['bookings'])
    if change is not None:
        insights.append(f"Bookings over the last 7 days: {f['last_7_days']['bookings']} "
                        f"({'+' if change >= 0 else ''}{change}% vs the week before).")
    nsr = f['last_7_days']['no_show_rate_pct']
    insights.append(f"No-show rate this week is {nsr}% (week before: {f['previous_7_days']['no_show_rate_pct']}%).")
    if f['forecast_peaks_rest_of_today']:
        peak = max(f['forecast_peaks_rest_of_today'], key=lambda p: p['predicted_pct'])
        insights.append(f"Forecast peak later today: {peak['zone']} at about {round(peak['predicted_pct'])}% "
                        f"around {peak['hour']}:00.")
        if peak['predicted_pct'] >= 80:
            actions.append(f"Expect {peak['zone']} to fill up around {peak['hour']}:00 — "
                           'point students to quieter zones in advance.')
    if f['open_issues']['high']:
        actions.append(f"Resolve {f['open_issues']['high']} high-priority issue report(s) first.")
    if f['qr_sharing_alerts']:
        actions.append(f"Review {f['qr_sharing_alerts']} student(s) flagged for repeated rejected scans.")
    if nsr >= 20:
        actions.append('No-shows are high: consider shortening the QR window or sending earlier reminders.')
    if f['waitlist_now']:
        actions.append(f"{f['waitlist_now']} student(s) are on the waitlist — check for seats held by no-shows.")
    if not f['scheduler_healthy']:
        actions.append('The background scheduler heartbeat is stale; restart it so expired holds get released.')
    if not actions:
        actions.append('No action needed right now — operations look normal.')
    return {'headline': headline, 'insights': insights[:5], 'actions': actions[:4]}


SYSTEM = (
    'You are an operations analyst for a university library seat-booking system. From the JSON facts, '
    'write a brief for the head librarian. Return ONLY JSON: {"headline": "<= 18 words", '
    '"insights": ["3 to 5 short sentences, each citing a number from the facts"], '
    '"actions": ["1 to 3 concrete recommended actions"]}. Never invent numbers. Plain text, no markdown.'
)


def admin_brief(now=None, refresh=False):
    now = now or timezone.now()
    key = 'smart:admin_brief'
    if not refresh:
        cached = cache.get(key)
        if cached:
            return cached
    facts = collect_facts(now)
    brief = {**rule_brief(facts), 'source': 'rules'}
    if llm.is_enabled():
        try:
            data, model = llm.complete_json(SYSTEM, str(facts), max_tokens=700)
            insights = [str(i) for i in data.get('insights', []) if str(i).strip()][:5]
            actions = [str(a) for a in data.get('actions', []) if str(a).strip()][:4]
            if data.get('headline') and insights:
                brief = {'headline': str(data['headline'])[:200], 'insights': insights,
                         'actions': actions or brief['actions'], 'source': model}
        except llm.LLMUnavailable:
            pass
    brief['generated_at'] = now.isoformat()
    brief['facts'] = facts
    cache.set(key, brief, CACHE_SECONDS)
    return brief
