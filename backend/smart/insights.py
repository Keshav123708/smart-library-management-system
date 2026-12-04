"""Personal study insights for students: hours, streaks, habits and badges."""
from collections import Counter, defaultdict
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from library.models import Booking, Zone

from . import llm


def _session_hours(booking, now):
    if not booking.checked_in_at:
        return 0.0
    end = booking.ended_at or now
    hours = (end - booking.checked_in_at).total_seconds() / 3600
    return max(0.0, min(hours, settings.SLMS['MAX_SESSION_HOURS']))


def _streaks(days, today):
    """Current streak (ending today or yesterday) and longest streak, in days."""
    if not days:
        return 0, 0
    ordered = sorted(days)
    longest = run = 1
    for prev, cur in zip(ordered, ordered[1:]):
        run = run + 1 if (cur - prev).days == 1 else 1
        longest = max(longest, run)
    current = 0
    cursor = today if today in days else today - timedelta(days=1)
    while cursor in days:
        current += 1
        cursor -= timedelta(days=1)
    return current, longest


BADGES = [
    # code, title, description
    ('first_session', 'First steps', 'Complete your first library session.'),
    ('early_bird', 'Early bird', 'Check in before 9 am five times.'),
    ('night_owl', 'Night owl', 'Study past 9 pm five times.'),
    ('streak_3', 'On a roll', 'Study 3 days in a row.'),
    ('streak_7', 'Week warrior', 'Study 7 days in a row.'),
    ('hours_25', 'Bookworm', 'Log 25 hours in the library.'),
    ('hours_100', 'Scholar', 'Log 100 hours in the library.'),
    ('explorer', 'Explorer', 'Study in every zone of the library.'),
    ('punctual', 'Always on time', 'Scan in on time for 10 bookings in a row.'),
    ('deep_focus', 'Deep focus', 'Complete a single session of 3 hours or more.'),
]


def student_insights(student, now=None):
    now = now or timezone.now()
    today = timezone.localdate(now)
    bookings = list(student.bookings.select_related('seat__zone').order_by('created_at'))
    sessions = [b for b in bookings if b.checked_in_at]

    hours_by_day = defaultdict(float)
    zone_hours = Counter()
    early = late = 0
    longest_session = 0.0
    arrival_minutes = []
    for b in sessions:
        h = _session_hours(b, now)
        local_in = timezone.localtime(b.checked_in_at)
        hours_by_day[local_in.date()] += h
        zone_hours[b.seat.zone_id] += h
        longest_session = max(longest_session, h)
        arrival_minutes.append(local_in.hour * 60 + local_in.minute)
        if local_in.hour < 9:
            early += 1
        end_local = timezone.localtime(b.ended_at or now)
        if end_local.hour >= 21:
            late += 1

    total_hours = sum(hours_by_day.values())
    current_streak, longest_streak = _streaks(set(hours_by_day), today)

    # weekly hours, last 8 weeks (Monday-based)
    week_start = today - timedelta(days=today.weekday())
    weekly = []
    for i in range(7, -1, -1):
        start = week_start - timedelta(weeks=i)
        hrs = sum(v for d, v in hours_by_day.items() if start <= d < start + timedelta(days=7))
        weekly.append({'week_start': start.isoformat(), 'hours': round(hrs, 1)})

    # last 35 days for the calendar heat strip
    calendar = [{'date': (today - timedelta(days=i)).isoformat(),
                 'hours': round(hours_by_day.get(today - timedelta(days=i), 0.0), 1)}
                for i in range(34, -1, -1)]

    recent = [b for b in bookings if b.status == Booking.Status.RELEASED][-10:]
    on_time_run = 0
    for b in reversed([b for b in bookings if b.status == Booking.Status.RELEASED]):
        if b.end_reason == Booking.EndReason.QR_EXPIRED:
            break
        if b.checked_in_at:
            on_time_run += 1
    expired_recent = sum(1 for b in recent if b.end_reason == Booking.EndReason.QR_EXPIRED)

    zones_total = Zone.objects.count()
    progress = {
        'first_session': (len(sessions), 1), 'early_bird': (early, 5), 'night_owl': (late, 5),
        'streak_3': (longest_streak, 3), 'streak_7': (longest_streak, 7),
        'hours_25': (round(total_hours, 1), 25), 'hours_100': (round(total_hours, 1), 100),
        'explorer': (len(zone_hours), zones_total or 4), 'punctual': (on_time_run, 10),
        'deep_focus': (round(longest_session, 1), 3),
    }
    badges = []
    for code, title, desc in BADGES:
        value, target = progress[code]
        badges.append({'code': code, 'title': title, 'description': desc, 'earned': value >= target,
                       'progress': min(value, target), 'target': target})

    zone_names = dict(Zone.objects.values_list('code', 'name'))
    favourite = zone_hours.most_common(1)[0][0] if zone_hours else None
    avg_arrival = None
    if arrival_minutes:
        mean = sum(arrival_minutes) / len(arrival_minutes)
        avg_arrival = f'{int(mean // 60):02d}:{int(mean % 60):02d}'

    month_start = today.replace(day=1)
    this_month = sum(v for d, v in hours_by_day.items() if d >= month_start)
    this_week = weekly[-1]['hours']
    last_week = weekly[-2]['hours']

    return {
        'student': {'roll_no': student.roll_no, 'name': student.name},
        'totals': {
            'hours': round(total_hours, 1), 'sessions': len(sessions),
            'this_week_hours': this_week, 'last_week_hours': last_week,
            'this_month_hours': round(this_month, 1),
            'avg_session_hours': round(total_hours / len(sessions), 1) if sessions else 0,
            'longest_session_hours': round(longest_session, 1),
        },
        'streak': {'current': current_streak, 'longest': longest_streak},
        'habits': {
            'favourite_zone': zone_names.get(favourite) if favourite else None,
            'avg_arrival': avg_arrival, 'early_sessions': early, 'late_sessions': late,
            'zone_hours': [{'zone': zone_names.get(z, z), 'hours': round(h, 1)}
                           for z, h in zone_hours.most_common()],
            'missed_qr_last_10': expired_recent,
        },
        'percentile_this_month': month_percentile(student, this_month, now),
        'weekly': weekly,
        'calendar': calendar,
        'badges': badges,
        'badges_earned': sum(1 for b in badges if b['earned']),
    }


def month_percentile(student, my_hours, now=None):
    """Share of students who studied fewer hours than you this month (anonymous)."""
    now = now or timezone.now()
    start = timezone.localtime(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    key = f'smart:month_hours:{start.date()}:{timezone.localtime(now):%H}'
    per_student = cache.get(key)
    if per_student is None:
        cap = settings.SLMS['MAX_SESSION_HOURS'] * 3600
        rows = (Booking.objects.filter(checked_in_at__gte=start, ended_at__isnull=False)
                .values_list('student_id', 'checked_in_at', 'ended_at'))
        per_student = defaultdict(float)
        for roll, start_at, end_at in rows:
            per_student[roll] += min((end_at - start_at).total_seconds(), cap) / 3600
        per_student = dict(per_student)
        cache.set(key, per_student, 3600)
    others = [h for roll, h in per_student.items() if roll != student.roll_no]
    if len(others) < 5:
        return None
    below = sum(1 for h in others if h < my_hours)
    return round(100 * below / len(others))


# --------------------------------------------------------------------------
# AI study tip
# --------------------------------------------------------------------------
def _rule_tip(data):
    t, s, h = data['totals'], data['streak'], data['habits']
    if t['sessions'] == 0:
        return ('Start small: book a seat for a focused 50-minute block today. '
                'The Silent Reading Hall is usually quietest in the early afternoon.')
    if h['missed_qr_last_10'] >= 2:
        return ('You let a few entry QRs expire recently. Book only when you are 5–10 minutes '
                'away so the seat stays yours and others are not kept waiting.')
    if s['current'] == 0 and s['longest'] >= 3:
        return (f"Your best streak was {s['longest']} days. One short session today restarts it — "
                'consistency beats long cramming sessions.')
    if t['this_week_hours'] < t['last_week_hours']:
        return (f"You have studied {t['this_week_hours']} h this week vs {t['last_week_hours']} h last week. "
                'Try two Pomodoro blocks (25 min focus + 5 min break) to get back on track.')
    if t['avg_session_hours'] > 3.5:
        return ('Your sessions are long. Take a 10-minute break every hour — '
                'retention drops sharply after about 90 minutes of continuous study.')
    return (f"Nice work — {t['this_week_hours']} h this week. Keep your {h['favourite_zone'] or 'usual'} "
            'routine and review yesterday\'s notes for 10 minutes before starting new material.')


def study_tip(student, data=None, now=None, refresh=False):
    """A short personalised tip (AI when available, rules otherwise), cached for the day."""
    now = now or timezone.now()
    key = f'smart:tip:{student.roll_no}:{timezone.localdate(now)}'
    if not refresh:
        cached = cache.get(key)
        if cached:
            return cached
    data = data or student_insights(student, now)
    tip = {'tip': _rule_tip(data), 'source': 'rules'}
    if llm.is_enabled():
        facts = {
            'total_hours': data['totals']['hours'], 'sessions': data['totals']['sessions'],
            'this_week_hours': data['totals']['this_week_hours'],
            'last_week_hours': data['totals']['last_week_hours'],
            'avg_session_hours': data['totals']['avg_session_hours'],
            'current_streak_days': data['streak']['current'], 'longest_streak_days': data['streak']['longest'],
            'favourite_zone': data['habits']['favourite_zone'], 'avg_arrival': data['habits']['avg_arrival'],
            'late_sessions': data['habits']['late_sessions'],
            'missed_qr_last_10': data['habits']['missed_qr_last_10'],
            'semester': getattr(student, 'semester', None),
        }
        try:
            result = llm.chat([
                {'role': 'system', 'content': (
                    'You are a friendly study coach in a university library app. Write ONE practical, '
                    'specific study tip (max 45 words) based on the student\'s library usage data. '
                    'Refer to at least one number from the data. No greeting, no markdown, no emojis.')},
                {'role': 'user', 'content': str(facts)},
            ], max_tokens=200, temperature=0.6)
            text = (result['message'].get('content') or '').strip().strip('"')
            if 20 <= len(text) <= 400:
                tip = {'tip': text, 'source': result['model']}
        except llm.LLMUnavailable:
            pass
    cache.set(key, tip, 6 * 3600)
    return tip
