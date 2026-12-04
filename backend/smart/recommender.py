"""Seat recommender: ranks free seats for one student, with reasons.

Score = requested amenities + the student's own habits (zones and seats
they keep coming back to) + a quiet neighbourhood (free seats around) −
how crowded the zone is forecast to be over the next two hours.
"""
from collections import Counter

from django.core.cache import cache
from django.utils import timezone

from library import analytics, forecast, services
from library.models import Amenity, Booking, Seat, Zone

ZONE_ALIASES = {
    'silent': 'A', 'quiet': 'A', 'reading': 'A', 'hall': 'A',
    'reference': 'B', 'stacks': 'B',
    'digital': 'C', 'computer': 'C', 'computers': 'C', 'terminal': 'C',
    'group': 'D', 'discussion': 'D', 'team': 'D', 'friends': 'D',
}
AMENITY_ALIASES = {
    'power': 'power', 'charging': 'power', 'charger': 'power', 'plug': 'power', 'socket': 'power',
    'outlet': 'power', 'laptop': 'power', 'window': 'window', 'sunlight': 'window', 'view': 'window',
    'lamp': 'lamp', 'light': 'lamp', 'computer': 'computer', 'pc': 'computer', 'terminal': 'computer',
    'accessible': 'accessible', 'wheelchair': 'accessible', 'group': 'group', 'silent': 'silent',
}


def cached_forecast(now=None):
    """Today's forecast, cached for five minutes (it reads four weeks of history)."""
    now = now or timezone.now()
    local = timezone.localtime(now)
    key = f'smart:forecast:{local.date()}:{local.hour}:{local.minute // 5}'
    data = cache.get(key)
    if data is None:
        try:
            data = forecast.forecast_day(local.date(), now=now)
        except Exception:  # noqa: BLE001 — recommendation must not fail on a forecast problem
            data = {'zones': []}
        cache.set(key, data, 300)
    return data


def zone_crowding(now=None):
    """Expected utilisation % per zone over the next two hours (forecast, else live)."""
    now = now or timezone.now()
    hour = timezone.localtime(now).hour
    _, live = analytics.occupancy_snapshot(now)
    crowd = {z['code']: float(z['utilisation_pct']) for z in live}
    for zone in cached_forecast(now).get('zones', []):
        upcoming = [p['predicted_pct'] for p in zone['hours'] if hour <= p['hour'] <= hour + 2]
        if upcoming and zone.get('method') == 'model':
            # blend: what is happening now + what the model expects next
            crowd[zone['code']] = round(0.5 * crowd.get(zone['code'], 0) + 0.5 * sum(upcoming) / len(upcoming), 1)
    return crowd


def parse_preferences(text):
    """Pull a zone and amenities out of free text ("quiet seat with a charger")."""
    words = [w.strip('.,!?') for w in (text or '').lower().split()]
    zone = None
    amenities = []
    for w in words:
        if len(w) <= 2 and w.upper() in ('A', 'B', 'C', 'D') and 'zone' in words:
            zone = w.upper()
        if w in ZONE_ALIASES and zone is None:
            zone = ZONE_ALIASES[w]
        if w in AMENITY_ALIASES and AMENITY_ALIASES[w] not in amenities:
            amenities.append(AMENITY_ALIASES[w])
    # "silent"/"group" describe the zone; don't also demand them as seat amenities
    amenities = [a for a in amenities if a not in ('silent', 'group')]
    if zone == 'C':
        amenities = [a for a in amenities if a != 'computer']
    return zone, amenities


def _habits(student):
    if student is None:
        return Counter(), Counter()
    past = (Booking.objects.filter(student=student, checked_in_at__isnull=False)
            .order_by('-created_at').values_list('seat_id', 'seat__zone_id')[:60])
    seats = Counter(s for s, _ in past)
    zones = Counter(z for _, z in past)
    return seats, zones


def recommend(student=None, zone=None, amenities=(), count=3, now=None):
    now = now or timezone.now()
    amenities = [a for a in amenities if a]
    valid_amenities = set(Amenity.objects.values_list('code', flat=True))
    amenities = [a for a in amenities if a in valid_amenities]
    zone = zone if zone and Zone.objects.filter(pk=zone).exists() else None

    seats = list(services.seats_with_status(Seat.objects.all()))
    occupied = set()
    for seat in seats:
        if services.status_of(seat, now) in ('pending', 'active'):
            occupied.add((seat.zone_id, seat.row, seat.col))

    fav_seats, fav_zones = _habits(student)
    total_visits = sum(fav_zones.values()) or 1
    crowd = zone_crowding(now)
    zone_names = dict(Zone.objects.values_list('code', 'name'))

    candidates = []
    for seat in seats:
        if not services.is_bookable(services.status_of(seat, now)):
            continue
        if zone and seat.zone_id != zone:
            continue
        codes = {a.code for a in seat.amenities.all()}
        matched = [a for a in amenities if a in codes]
        neighbours = [(seat.zone_id, seat.row + dr, seat.col + dc)
                      for dr in (-1, 0, 1) for dc in (-1, 0, 1) if dr or dc]
        busy_near = sum(1 for n in neighbours if n in occupied)
        zone_crowd = crowd.get(seat.zone_id, 0.0)

        score = 30.0 * len(matched) - (40.0 if amenities and len(matched) < len(amenities) else 0)
        score += 20.0 * fav_zones[seat.zone_id] / total_visits + (8.0 if fav_seats[seat.seat_id] else 0)
        score += 12.0 - 5.0 * busy_near
        score -= 0.25 * zone_crowd

        reasons = []
        if matched:
            labels = dict(Amenity.objects.values_list('code', 'label'))
            reasons.append('Has ' + ' and '.join(labels[m].lower() for m in matched))
        if busy_near == 0:
            reasons.append('No one in the seats around it')
        elif busy_near <= 2:
            reasons.append(f'Only {busy_near} neighbour{"s" if busy_near > 1 else ""} occupied')
        if fav_seats[seat.seat_id] >= 2:
            reasons.append(f'You have sat here {fav_seats[seat.seat_id]} times')
        elif fav_zones[seat.zone_id] / total_visits >= 0.4 and fav_zones[seat.zone_id] >= 3:
            reasons.append(f'Your usual zone ({zone_names.get(seat.zone_id)})')
        if zone_crowd < 40:
            reasons.append(f'Zone expected to stay quiet (~{round(zone_crowd)}% full)')
        elif zone_crowd >= 75:
            reasons.append(f'Zone is busy (~{round(zone_crowd)}% full) — book soon')

        candidates.append({
            'seat_id': seat.seat_id, 'zone': seat.zone_id, 'zone_name': zone_names.get(seat.zone_id),
            'amenities': sorted(codes), 'score': round(score, 1), 'reasons': reasons[:3],
            'expected_crowding_pct': round(zone_crowd), '_pos': (seat.row, seat.col),
        })

    candidates.sort(key=lambda c: (-c['score'], c['seat_id']))
    # spread the picks: don't suggest three seats next to each other
    picked = []
    for cand in candidates:
        if len(picked) >= count:
            break
        r, c = cand['_pos']
        if any(p['zone'] == cand['zone'] and abs(p['_pos'][0] - r) <= 1 and abs(p['_pos'][1] - c) <= 1
               for p in picked):
            continue
        picked.append(cand)
    for item in picked:
        item.pop('_pos', None)
    return {
        'zone': zone, 'amenities': amenities, 'recommendations': picked,
        'free_matching': len(candidates),
    }
