"""Booking / seat engine (report Section 3.2, Figure 1).

Closed loop: book → 10-minute entry QR → gate scan (pending → active)
→ exit scan (release) — with the scheduler releasing any booking whose QR
was not scanned in time, and the next waitlisted student notified on every
release. All state changes go through this module so the rules live in one
place (Section 4.1).
"""
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import OuterRef, Q, Subquery
from django.utils import timezone

from . import qr, realtime
from .models import Booking, QRToken, ScanLog, Seat, Waitlist
from .notifications import notify

logger = logging.getLogger('slms.engine')

RECENTLY_RELEASED_SECONDS = 120


class BookingError(Exception):
    def __init__(self, message, code='booking_error', status=400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def rules():
    return settings.SLMS


def _parse_hhmm(value):
    hours, minutes = (int(part) for part in value.split(':'))
    return time(hours, minutes)


def closing_datetime(for_dt):
    local = timezone.localtime(for_dt)
    closing = _parse_hhmm(rules()['CLOSING_TIME'])
    return timezone.make_aware(datetime.combine(local.date(), closing), timezone.get_current_timezone())


def opening_datetime(for_dt):
    local = timezone.localtime(for_dt)
    opening = _parse_hhmm(rules().get('OPENING_TIME', '00:00'))
    return timezone.make_aware(datetime.combine(local.date(), opening), timezone.get_current_timezone())


def library_is_open(now=None):
    now = now or timezone.now()
    return opening_datetime(now) <= now < closing_datetime(now)


# --------------------------------------------------------------------------
# Seat status (derived, never stored)
# --------------------------------------------------------------------------
def seats_with_status(queryset=None):
    queryset = queryset if queryset is not None else Seat.objects.all()
    open_bookings = Booking.objects.filter(
        seat=OuterRef('pk'), status__in=Booking.OPEN_STATUSES).order_by('-created_at')
    last_release = Booking.objects.filter(
        seat=OuterRef('pk'), status=Booking.Status.RELEASED).order_by('-ended_at')
    return (
        queryset.select_related('zone').prefetch_related('amenities')
        .annotate(
            open_status=Subquery(open_bookings.values('status')[:1]),
            open_booking_id=Subquery(open_bookings.values('pk')[:1]),
            open_student_id=Subquery(open_bookings.values('student_id')[:1]),
            open_deadline=Subquery(open_bookings.values('entry_deadline')[:1]),
            last_released_at=Subquery(last_release.values('ended_at')[:1]),
        )
    )


def status_of(seat, now=None):
    """free | pending | active | released (just freed) | unavailable."""
    now = now or timezone.now()
    if not seat.is_active:
        return 'unavailable'
    if seat.open_status:
        return seat.open_status
    if seat.last_released_at and (now - seat.last_released_at).total_seconds() < RECENTLY_RELEASED_SECONDS:
        return 'released'
    return 'free'


def is_bookable(status):
    return status in ('free', 'released')


# --------------------------------------------------------------------------
# Booking lifecycle
# --------------------------------------------------------------------------
def _issue_token(booking, purpose, expires_at=None):
    return QRToken.objects.create(booking=booking, purpose=purpose, expires_at=expires_at)


def current_token(booking):
    purpose = QRToken.Purpose.ENTRY if booking.status == Booking.Status.PENDING else QRToken.Purpose.EXIT
    return (booking.qr_tokens.filter(purpose=purpose, used_at__isnull=True, revoked_at__isnull=True)
            .order_by('-issued_at').first())


def book_seat(student, seat_id, now=None):
    now = now or timezone.now()
    if student.is_blocked:
        raise BookingError('Your account is blocked from booking. Please contact the library desk.',
                           'student_blocked', 403)
    if not library_is_open(now):
        raise BookingError('The library is closed. Bookings open again at opening time.', 'closed', 409)

    sweep(now, include_sessions=False)  # clear stale holds before checking availability

    with transaction.atomic():
        seat = Seat.objects.select_for_update().select_related('zone').filter(pk=seat_id).first()
        if seat is None:
            raise BookingError('Seat not found.', 'seat_not_found', 404)
        if not seat.is_active:
            raise BookingError(f'Seat {seat.pk} is out of service.', 'seat_unavailable', 409)
        if Booking.objects.filter(student=student, status__in=Booking.OPEN_STATUSES).exists():
            raise BookingError('You already have a pending or active booking.', 'already_booked', 409)
        if Booking.objects.filter(seat=seat, status__in=Booking.OPEN_STATUSES).exists():
            raise BookingError(f'Seat {seat.pk} was just taken. Please pick another seat.',
                               'seat_taken', 409)
        deadline = now + timedelta(minutes=rules()['QR_VALID_MINUTES'])
        try:
            with transaction.atomic():
                booking = Booking.objects.create(
                    student=student, seat=seat, created_at=now, entry_deadline=deadline,
                    open_seat_lock=seat.pk, open_student_lock=student.pk,
                )
        except IntegrityError as exc:
            raise BookingError(f'Seat {seat.pk} was just taken. Please pick another seat.',
                               'seat_taken', 409) from exc
        _issue_token(booking, QRToken.Purpose.ENTRY, expires_at=deadline)
        Waitlist.objects.filter(
            student=student, status__in=[Waitlist.Status.WAITING, Waitlist.Status.NOTIFIED],
        ).update(status=Waitlist.Status.FULFILLED)
        realtime.seat_changed(seat.pk)
        realtime.booking_changed(booking)
    logger.info('Booking #%s: %s booked %s', booking.pk, student.pk, seat.pk)
    return booking


def release_booking(booking, reason, now=None, expected_status=None):
    """Close an open booking, free its seat and notify the waitlist.

    Returns True if this call released it (False if it was already closed).
    """
    now = now or timezone.now()
    with transaction.atomic():
        locked = (Booking.objects.select_for_update().select_related('seat', 'student__user')
                  .filter(pk=booking.pk).first())
        if locked is None or not locked.is_open:
            return False
        if expected_status and locked.status != expected_status:
            return False
        locked.status = Booking.Status.RELEASED
        locked.ended_at = now
        locked.end_reason = reason
        locked.open_seat_lock = None
        locked.open_student_lock = None
        locked.save(update_fields=['status', 'ended_at', 'end_reason',
                                   'open_seat_lock', 'open_student_lock'])
        locked.qr_tokens.filter(used_at__isnull=True, revoked_at__isnull=True).update(revoked_at=now)

        student_message = {
            Booking.EndReason.QR_EXPIRED: (
                'Booking expired',
                f'Your QR for seat {locked.seat_id} was not scanned within '
                f'{rules()["QR_VALID_MINUTES"]} minutes, so the seat was released.'),
            Booking.EndReason.SESSION_TIMEOUT: (
                'Session closed',
                f'Your session at seat {locked.seat_id} was closed automatically '
                '(session limit or library closing time).'),
            Booking.EndReason.ADMIN: (
                'Booking released by library staff',
                f'Your booking for seat {locked.seat_id} was released by the library administrator.'),
        }.get(reason)
        if student_message:
            notify(locked.student.user, student_message[0], student_message[1], kind='warning',
                   url='/pass')
        realtime.seat_changed(locked.seat_id)
        realtime.booking_changed(locked)

        if locked.seat.is_active:
            notify_next_waitlisted(locked.seat, now)
    logger.info('Booking #%s released (%s)', locked.pk, reason)
    booking.refresh_from_db()
    return True


def cancel_booking(booking, now=None):
    if not booking.is_open:
        raise BookingError('This booking is already closed.', 'already_closed', 409)
    if booking.status == Booking.Status.ACTIVE:
        raise BookingError('You are checked in. Scan your exit QR at the gate when you leave.',
                           'checked_in', 409)
    release_booking(booking, Booking.EndReason.CANCELLED, now=now)


def notify_next_waitlisted(seat, now=None):
    now = now or timezone.now()
    entry = (Waitlist.objects.select_for_update().select_related('student__user')
             .filter(status=Waitlist.Status.WAITING)
             .filter(Q(zone=seat.zone_id) | Q(zone__isnull=True))
             .order_by('joined_at').first())
    if entry is None:
        return None
    entry.status = Waitlist.Status.NOTIFIED
    entry.notified_at = now
    entry.offered_seat = seat
    entry.save(update_fields=['status', 'notified_at', 'offered_seat'])
    notify(entry.student.user, f'Seat {seat.pk} is now free',
           f'A seat opened up in {seat.zone.name}. Book it from the seat map before someone else does.',
           kind='success', url='/seats')
    return entry


def join_waitlist(student, zone=None):
    if Booking.objects.filter(student=student, status__in=Booking.OPEN_STATUSES).exists():
        raise BookingError('You already have a booking.', 'already_booked', 409)
    seats = seats_with_status(Seat.objects.filter(zone=zone) if zone else None)
    if any(is_bookable(status_of(seat)) for seat in seats):
        raise BookingError('Seats are still free in this zone. Book one directly.', 'seats_free', 409)
    entry, _ = Waitlist.objects.get_or_create(student=student, zone=zone, status=Waitlist.Status.WAITING)
    return entry


def waitlist_position(entry):
    if entry.status != Waitlist.Status.WAITING:
        return None
    ahead = Waitlist.objects.filter(status=Waitlist.Status.WAITING, joined_at__lt=entry.joined_at)
    if entry.zone_id:
        ahead = ahead.filter(Q(zone=entry.zone_id) | Q(zone__isnull=True))
    return ahead.count() + 1


# --------------------------------------------------------------------------
# Gate scan
# --------------------------------------------------------------------------
@dataclass
class ScanResult:
    ok: bool
    event: str
    message: str
    seat_id: str = ''
    zone: str = ''
    student_name: str = ''
    roll_no: str = ''
    booking_id: int = None
    scanned_at: str = field(default_factory=lambda: timezone.now().isoformat())

    def as_dict(self):
        return asdict(self)


def _log(result, booking=None, student=None, staff=None, device=''):
    log = ScanLog.objects.create(
        booking=booking, student=student or (booking.student if booking else None),
        event=result.event, result=ScanLog.Result.ACCEPTED if result.ok else ScanLog.Result.REJECTED,
        reason=result.message[:120], scanned_by=staff, device=device[:60],
    )
    realtime.scan_logged(log)
    return result


def process_scan(raw_value, staff=None, device='', now=None):
    """Validate a scanned QR and apply entry/exit. A failed or ambiguous scan
    never changes seat state (SRS 2.2.4.2)."""
    now = now or timezone.now()
    try:
        payload = qr.decode_token(raw_value)
    except qr.InvalidQR as exc:
        return _log(ScanResult(False, ScanLog.Event.UNKNOWN, str(exc)), staff=staff, device=device)

    with transaction.atomic():
        token = (QRToken.objects.select_for_update().filter(pk=payload['t'], booking_id=payload['b'])
                 .first())
        if token is None or not qr.nonce_matches(payload, token) or token.purpose != payload['p']:
            return _log(ScanResult(False, ScanLog.Event.UNKNOWN, 'QR does not match any booking.'),
                        staff=staff, device=device)

        booking = (Booking.objects.select_for_update().select_related('seat__zone', 'student')
                   .get(pk=token.booking_id))
        base = dict(event=token.purpose, seat_id=booking.seat_id, zone=booking.seat.zone.name,
                    student_name=booking.student.name, roll_no=booking.student_id,
                    booking_id=booking.pk)

        def reject(message):
            return _log(ScanResult(False, message=message, **base), booking=booking, staff=staff,
                        device=device)

        if token.used_at:
            return reject('This QR has already been used (single-use).')
        if token.revoked_at:
            return reject('This QR is no longer valid because the booking has ended.')

        if token.purpose == QRToken.Purpose.ENTRY:
            if booking.status != Booking.Status.PENDING:
                return reject('Booking is not awaiting entry.')
            if token.expires_at and now > token.expires_at:
                release_booking(booking, Booking.EndReason.QR_EXPIRED, now=now)
                return reject(f'QR expired. Seat {booking.seat_id} has been released.')
            token.used_at = now
            token.save(update_fields=['used_at'])
            booking.status = Booking.Status.ACTIVE
            booking.checked_in_at = now
            booking.save(update_fields=['status', 'checked_in_at'])
            _issue_token(booking, QRToken.Purpose.EXIT)
            realtime.seat_changed(booking.seat_id)
            realtime.booking_changed(booking)
            result = ScanResult(True, message=f'Entry confirmed. Seat {booking.seat_id} is now active.',
                                **base)
            return _log(result, booking=booking, staff=staff, device=device)

        # Exit
        if booking.status != Booking.Status.ACTIVE:
            return reject('Booking is not checked in.')
        token.used_at = now
        token.save(update_fields=['used_at'])
        release_booking(booking, Booking.EndReason.EXITED, now=now)
        result = ScanResult(True, message=f'Exit logged. Seat {booking.seat_id} is released.', **base)
        return _log(result, booking=booking, staff=staff, device=device)


# --------------------------------------------------------------------------
# Scheduler sweep (APScheduler job — see library/scheduler.py)
# --------------------------------------------------------------------------
def sweep(now=None, include_sessions=True):
    """Release expired entry QRs and (optionally) over-long / after-closing sessions.

    The scheduler calls this with ``include_sessions=True`` every sweep
    interval. Request handlers call the cheap ``include_sessions=False`` form
    as a safety net, so a stopped scheduler can never leave an expired hold
    on the seat map (risk matrix, Table 4).
    """
    now = now or timezone.now()
    released = 0
    for booking in Booking.objects.filter(status=Booking.Status.PENDING, entry_deadline__lt=now):
        released += release_booking(booking, Booking.EndReason.QR_EXPIRED, now=now,
                                    expected_status=Booking.Status.PENDING)
    if not include_sessions:
        return released

    for booking in Booking.objects.filter(status=Booking.Status.ACTIVE).select_related('student__user'):
        if now >= session_end(booking):
            released += release_booking(booking, Booking.EndReason.SESSION_TIMEOUT, now=now,
                                        expected_status=Booking.Status.ACTIVE)
    send_reminders(now)
    return released


def session_end(booking):
    """When an active session is closed automatically if no exit scan happens."""
    started = booking.checked_in_at or booking.created_at
    return min(started + timedelta(hours=rules()['MAX_SESSION_HOURS']), closing_datetime(started))


def send_reminders(now=None):
    """Warn before a hold expires and before a session is auto-closed (once each)."""
    now = now or timezone.now()
    sent = 0
    qr_window = timedelta(minutes=rules()['QR_REMINDER_MINUTES'])
    expiring = Booking.objects.filter(
        status=Booking.Status.PENDING, reminder_sent_at__isnull=True,
        entry_deadline__gt=now, entry_deadline__lte=now + qr_window,
    ).select_related('student__user')
    for booking in expiring:
        if Booking.objects.filter(pk=booking.pk, reminder_sent_at__isnull=True).update(reminder_sent_at=now):
            minutes = max(1, round((booking.entry_deadline - now).total_seconds() / 60))
            notify(booking.student.user, f'{minutes} min left to reach the gate',
                   f'Scan your pass for seat {booking.seat_id} before '
                   f'{timezone.localtime(booking.entry_deadline):%H:%M} or the seat is released.',
                   kind='warning', url='/pass')
            sent += 1

    warn_window = timedelta(minutes=rules()['SESSION_WARNING_MINUTES'])
    for booking in Booking.objects.filter(status=Booking.Status.ACTIVE, ending_warned_at__isnull=True
                                          ).select_related('student__user'):
        end = session_end(booking)
        if now < end <= now + warn_window and Booking.objects.filter(
                pk=booking.pk, ending_warned_at__isnull=True).update(ending_warned_at=now):
            notify(booking.student.user, 'Your session ends soon',
                   f'Seat {booking.seat_id} will be released at {timezone.localtime(end):%H:%M}. '
                   'Scan your exit pass at the gate when you leave.', kind='warning', url='/pass')
            sent += 1
    return sent
