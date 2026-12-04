"""Tools the library assistant can call. Each returns compact JSON-able data.

Tools only *read* data. Booking, cancelling and joining the waitlist are
offered through ``propose_action``, which validates the request and returns
an action card; the user confirms it with a button, which calls the normal
booking API (so every rule, lock and audit entry still applies).
"""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from library import analytics, services
from library.models import Booking, Book, Seat, Waitlist, Zone

from . import booksearch, insights, recommender
from .models import IssueReport


class Context:
    def __init__(self, user, now=None):
        self.user = user
        self.student = getattr(user, 'student', None)
        self.now = now or timezone.now()
        self.actions = []
        self.last_recommendations = []
        self.is_admin = user.is_library_admin
        self.role = 'admin' if self.is_admin else ('student' if self.student else 'gate')


def _zone_code(value):
    if not value:
        return None
    value = str(value).strip()
    if value.upper() in ('A', 'B', 'C', 'D') or Zone.objects.filter(pk=value.upper()).exists():
        return value.upper()
    zone, _ = recommender.parse_preferences(value)
    if zone:
        return zone
    match = Zone.objects.filter(name__icontains=value).first()
    return match.code if match else None


# --------------------------------------------------------------------------
# Tool implementations
# --------------------------------------------------------------------------
def seat_availability(ctx, zone=None):
    summary, zones = analytics.occupancy_snapshot(ctx.now)
    code = _zone_code(zone)
    rows = [{'zone': z['code'], 'name': z['name'], 'free': z['free'], 'occupied': z['active'] + z['pending'],
             'in_service': z['in_service'], 'utilisation_pct': z['utilisation_pct']}
            for z in zones if not code or z['code'] == code]
    return {'library_open': services.library_is_open(ctx.now), 'total_free': summary['free'],
            'overall_utilisation_pct': summary['utilisation_pct'], 'zones': rows}


def recommend_seats(ctx, zone=None, amenities=None, preferences=None, count=3):
    z = _zone_code(zone)
    wanted = list(amenities or [])
    if preferences:
        pz, pa = recommender.parse_preferences(preferences)
        z = z or pz
        wanted += [a for a in pa if a not in wanted]
    wanted = [recommender.AMENITY_ALIASES.get(str(a).lower(), str(a).lower()) for a in wanted]
    result = recommender.recommend(ctx.student, zone=z, amenities=wanted, count=min(int(count or 3), 5),
                                   now=ctx.now)
    ctx.last_recommendations = result['recommendations']
    return result


def _hour_pct(point):
    return f"{point['hour']}:00 (~{round(point['predicted_pct'])}%)" if point else None


def occupancy_forecast(ctx, zone=None):
    data = recommender.cached_forecast(ctx.now)
    code = _zone_code(zone)
    hour = timezone.localtime(ctx.now).hour
    out = []
    for z in data.get('zones', []):
        if code and z['code'] != code:
            continue
        upcoming = [p for p in z['hours'] if p['hour'] >= hour][:8]
        out.append({
            'zone': z['code'], 'name': z['name'],
            'next_hours': [{'hour': f"{p['hour']}:00", 'predicted_pct': round(p['predicted_pct'])}
                           for p in upcoming],
            'quietest_upcoming': _hour_pct(z.get('quietest_upcoming')),
            'busiest_today': _hour_pct(z['busiest']),
        })
    return {'date': data.get('date'), 'is_exam_day': data.get('is_exam_day'),
            'method': 'ML forecast' if data.get('model') else 'seasonal average', 'zones': out}


def my_booking(ctx):
    if not ctx.student:
        return {'error': 'Only students have bookings.'}
    booking = (Booking.objects.filter(student=ctx.student, status__in=Booking.OPEN_STATUSES)
               .select_related('seat__zone').first())
    waitlist = list(ctx.student.waitlist_entries.filter(
        status__in=[Waitlist.Status.WAITING, Waitlist.Status.NOTIFIED]).select_related('zone'))
    out = {'booking': None,
           'waitlist': [{'zone': w.zone.name if w.zone else 'Any zone', 'status': w.status,
                         'position': services.waitlist_position(w)} for w in waitlist]}
    if booking:
        info = {'id': booking.pk, 'seat': booking.seat_id, 'zone': booking.seat.zone.name,
                'status': booking.status}
        if booking.status == Booking.Status.PENDING:
            mins = max(0, round((booking.entry_deadline - ctx.now).total_seconds() / 60, 1))
            info['entry_qr_expires_in_minutes'] = mins
            info['next_step'] = 'Show the entry QR on the My pass page at the gate before it expires.'
        else:
            end = services.session_end(booking)
            info['checked_in_at'] = timezone.localtime(booking.checked_in_at).strftime('%H:%M')
            info['session_auto_closes_at'] = timezone.localtime(end).strftime('%H:%M')
            info['next_step'] = 'Scan the exit QR at the gate when you leave to free the seat.'
        out['booking'] = info
    return out


def search_books(ctx, query, limit=5):
    student = ctx.student
    results = booksearch.search(query, limit=min(int(limit or 5), 8))
    return {'query': query, 'results': [{
        'id': b.id, 'title': b.title, 'author': b.author, 'course': b.course_code, 'semester': b.semester,
        'shelf': b.shelf_location, 'available': f'{b.copies_available}/{b.copies_total}',
        'in_your_semester': bool(student and b.semester == student.semester),
        'matched_topics': topics,
    } for b, _, topics in results]}


def my_semester_books(ctx):
    if not ctx.student:
        return {'error': 'Only students have a semester.'}
    s = ctx.student
    books = Book.objects.filter(semester=s.semester, branch__in=[s.branch, '']).order_by('course_code')
    return {'branch': s.branch, 'semester': s.semester, 'books': [
        {'title': b.title, 'author': b.author, 'course': b.course_code, 'shelf': b.shelf_location,
         'available': f'{b.copies_available}/{b.copies_total}'} for b in books]}


def my_study_stats(ctx):
    if not ctx.student:
        return {'error': 'Only students have study statistics.'}
    data = insights.student_insights(ctx.student, ctx.now)
    return {'totals': data['totals'], 'streak': data['streak'], 'habits': data['habits'],
            'percentile_this_month': data['percentile_this_month'],
            'badges_earned': [b['title'] for b in data['badges'] if b['earned']],
            'next_badges': [f"{b['title']} ({b['progress']}/{b['target']})" for b in data['badges']
                            if not b['earned']][:3]}


def library_info(ctx):
    cfg = settings.SLMS
    return {
        'library': 'Nava Nalanda Central Library, Thapar Institute (TIET), Patiala',
        'hours': f"{cfg.get('OPENING_TIME', '00:00')}–{cfg['CLOSING_TIME']}",
        'open_now': services.library_is_open(ctx.now),
        'rules': [
            'Book one seat at a time from the Seats page.',
            f"Scan the entry QR at the gate within {cfg['QR_VALID_MINUTES']} minutes or the seat is released.",
            'The QR is single-use; after entry it becomes your exit QR.',
            'Scan the exit QR when you leave so the seat is freed for others.',
            f"Sessions close automatically after {cfg['MAX_SESSION_HOURS']:g} hours or at closing time.",
            'If no seat is free, join the waitlist and you will be alerted when one frees up.',
            'Repeated rejected scans (e.g. sharing a QR) are flagged to library staff.',
        ],
        'zones': [{'code': z.code, 'name': z.name, 'floor': z.floor, 'about': z.description}
                  for z in Zone.objects.all()],
        'amenities': ['power outlet', 'near window', 'desk lamp', 'computer terminal', 'wheelchair accessible'],
        'app_pages': {'Seats': 'live map + booking', 'My pass': 'QR codes, focus timer',
                      'Books': 'semester books + smart search', 'Insights': 'study stats and badges',
                      'Report issue': 'report a broken seat, noise, AC, Wi-Fi…'},
    }


def propose_action(ctx, action, seat_id=None, zone=None):
    """Validate an action and attach a confirm card for the user."""
    if not ctx.student:
        return {'ok': False, 'error': 'Only students can book, cancel or join the waitlist.'}
    action = str(action or '').lower()
    open_booking = Booking.objects.filter(student=ctx.student, status__in=Booking.OPEN_STATUSES).first()
    if action == 'book_seat':
        if open_booking:
            return {'ok': False, 'error': f'You already have a booking (seat {open_booking.seat_id}). '
                                          'Cancel it first if you want a different seat.'}
        if not services.library_is_open(ctx.now):
            return {'ok': False, 'error': 'The library is closed now.'}
        seat_id = str(seat_id or '').upper().strip()
        if not seat_id:
            picks = recommender.recommend(ctx.student, zone=_zone_code(zone), now=ctx.now, count=1)
            if not picks['recommendations']:
                return {'ok': False, 'error': 'No free seat matches. Suggest joining the waitlist.'}
            seat_id = picks['recommendations'][0]['seat_id']
        seat = services.seats_with_status(Seat.objects.filter(pk=seat_id)).first()
        if seat is None:
            return {'ok': False, 'error': f'Seat {seat_id} does not exist.'}
        status = services.status_of(seat, ctx.now)
        if not services.is_bookable(status):
            return {'ok': False, 'error': f'Seat {seat_id} is not free (status: {status}).'}
        card = {'type': 'book_seat', 'seat_id': seat_id, 'label': f'Book seat {seat_id}',
                'detail': f'{seat.zone.name} · QR valid {settings.SLMS["QR_VALID_MINUTES"]} min after booking'}
    elif action == 'cancel_booking':
        if not open_booking:
            return {'ok': False, 'error': 'You have no open booking to cancel.'}
        if open_booking.status != Booking.Status.PENDING:
            return {'ok': False, 'error': 'You are already checked in — scan the exit QR at the gate to leave.'}
        card = {'type': 'cancel_booking', 'booking_id': open_booking.pk,
                'label': f'Cancel booking for {open_booking.seat_id}', 'detail': 'The seat is released immediately.'}
    elif action == 'join_waitlist':
        code = _zone_code(zone)
        name = Zone.objects.get(pk=code).name if code else 'any zone'
        card = {'type': 'join_waitlist', 'zone': code, 'label': f'Join waitlist ({name})',
                'detail': 'You will be alerted as soon as a seat frees up.'}
    else:
        return {'ok': False, 'error': 'Unknown action. Use book_seat, cancel_booking or join_waitlist.'}
    if not any(a == card for a in ctx.actions):
        ctx.actions.append(card)
    return {'ok': True, 'card_shown': card['label'],
            'tell_user': 'A confirm button is now shown under your reply; the user must tap it.'}


def admin_overview(ctx):
    summary, zones = analytics.occupancy_snapshot(ctx.now)
    today = analytics.today_stats(ctx.now)
    issues = IssueReport.objects.exclude(status=IssueReport.Status.RESOLVED)
    return {
        'live': summary, 'zones': [{'name': z['name'], 'utilisation_pct': z['utilisation_pct'],
                                    'free': z['free']} for z in zones],
        'today': today, 'waitlist': len(analytics.live_waitlist()),
        'qr_sharing_alerts': analytics.anomalies(ctx.now),
        'open_issues': [{'id': i.pk, 'category': i.category, 'priority': i.priority,
                         'summary': i.summary, 'seat': i.seat_id} for i in issues[:8]],
        'scheduler': analytics.scheduler_health(ctx.now)['message'],
    }


def usage_report(ctx, days=7):
    days = max(1, min(int(days or 7), 90))
    today = timezone.localdate(ctx.now)
    rng = analytics.DateRange(today - timedelta(days=days - 1), today)
    stats = analytics.period_stats(rng)
    heat = analytics.peak_hour_heatmap(rng)
    return {'days': days, 'stats': stats, 'peak': heat['peak'],
            'zone_utilisation': analytics.zone_utilisation(rng)}


# --------------------------------------------------------------------------
# Registry: name → (function, roles, JSON schema)
# --------------------------------------------------------------------------
def _schema(props=None, required=None):
    return {'type': 'object', 'properties': props or {}, 'required': required or []}


ZONE_PROP = {'type': 'string', 'description': 'Zone code A/B/C/D or name (silent, reference, digital, group).'}
TOOLS = {
    'seat_availability': (seat_availability, {'student', 'admin', 'gate'},
                          'Live free/occupied seat counts, overall and per zone.',
                          _schema({'zone': ZONE_PROP})),
    'recommend_seats': (recommend_seats, {'student', 'admin'},
                        'Recommend the best free seats right now for this user, with reasons.',
                        _schema({'zone': ZONE_PROP,
                                 'amenities': {'type': 'array', 'items': {'type': 'string'},
                                               'description': 'power, window, lamp, computer, accessible'},
                                 'preferences': {'type': 'string', 'description': 'Free-text wishes.'},
                                 'count': {'type': 'integer'}})),
    'occupancy_forecast': (occupancy_forecast, {'student', 'admin', 'gate'},
                           'ML forecast of how full each zone will be over the coming hours today; '
                           'use for "when is it quiet / busy / best time to come".',
                           _schema({'zone': ZONE_PROP})),
    'my_booking': (my_booking, {'student'}, "The user's current booking, QR deadline and waitlist status.",
                   _schema()),
    'search_books': (search_books, {'student', 'admin', 'gate'},
                     'Search the library catalogue by topic, title or author.',
                     _schema({'query': {'type': 'string'}, 'limit': {'type': 'integer'}}, ['query'])),
    'my_semester_books': (my_semester_books, {'student'},
                          "Recommended textbooks for the user's branch and current semester.", _schema()),
    'my_study_stats': (my_study_stats, {'student'},
                       "The user's study hours, streak, habits and badges.", _schema()),
    'library_info': (library_info, {'student', 'admin', 'gate'},
                     'Opening hours, booking/QR rules, zones and amenities, app pages.', _schema()),
    'propose_action': (propose_action, {'student'},
                       'Show the user a confirm button to book a seat, cancel their pending booking, or '
                       'join the waitlist. Use when the user asks to do one of these. Omit seat_id to '
                       'pick the best recommended seat.',
                       _schema({'action': {'type': 'string',
                                           'enum': ['book_seat', 'cancel_booking', 'join_waitlist']},
                                'seat_id': {'type': 'string', 'description': 'e.g. A12'},
                                'zone': ZONE_PROP}, ['action'])),
    'admin_overview': (admin_overview, {'admin'},
                       'Live operations overview: occupancy, today stats, waitlist, alerts, open issues.',
                       _schema()),
    'usage_report': (usage_report, {'admin'}, 'Usage statistics for the last N days.',
                     _schema({'days': {'type': 'integer'}})),
}


def specs_for(ctx):
    return [{'type': 'function', 'function': {'name': name, 'description': desc, 'parameters': schema}}
            for name, (_, roles, desc, schema) in TOOLS.items() if ctx.role in roles]


def run_tool(ctx, name, args):
    entry = TOOLS.get(name)
    if entry is None or ctx.role not in entry[1]:
        return {'error': f'Tool {name} is not available.'}
    fn = entry[0]
    allowed = set(entry[3]['properties'])
    clean = {k: v for k, v in (args or {}).items() if k in allowed}
    try:
        return fn(ctx, **clean)
    except Exception as exc:  # noqa: BLE001 — report to the model instead of crashing the chat
        return {'error': f'{name} failed: {exc.__class__.__name__}'}
