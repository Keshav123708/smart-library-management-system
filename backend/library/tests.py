from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import BranchCode, Student, User

from . import qr, services
from .models import Book, Booking, Notification, QRToken, ScanLog, SchedulerHeartbeat, Seat, Waitlist, Zone
from .scheduler import run_sweep_job

CSE = 'Computer Science and Engineering'


def make_student(roll, name='Student'):
    user = User.objects.create_user(roll, password='Student@2026')
    return Student.objects.create(roll_no=roll, user=user, name=name)


class EngineTestCase(TestCase):
    def setUp(self):
        BranchCode.objects.create(code='03', branch=CSE)
        self.zone = Zone.objects.create(code='A', name='Silent Reading Hall')
        self.zone_b = Zone.objects.create(code='B', name='Reference', display_order=1)
        self.seat1 = Seat.objects.create(seat_id='A01', zone=self.zone, row=1, col=1)
        self.seat2 = Seat.objects.create(seat_id='A02', zone=self.zone, row=1, col=2)
        self.alice = make_student('102303001', 'Alice')
        self.bob = make_student('102303002', 'Bob')
        self.carol = make_student('102303003', 'Carol')
        self.gate = User.objects.create_user('gate', password='Gate@2026', role=User.Role.GATE_STAFF)

    def entry_qr(self, booking):
        return qr.encode_token(booking.qr_tokens.get(purpose=QRToken.Purpose.ENTRY))

    def exit_qr(self, booking):
        return qr.encode_token(booking.qr_tokens.get(purpose=QRToken.Purpose.EXIT))


class BookingFlowTests(EngineTestCase):
    def test_full_cycle_book_scan_exit(self):
        booking = services.book_seat(self.alice, 'A01')
        self.assertEqual(booking.status, Booking.Status.PENDING)
        token = booking.qr_tokens.get()
        self.assertEqual(token.purpose, 'entry')
        self.assertAlmostEqual((token.expires_at - booking.created_at).total_seconds(), 600, delta=1)
        seat = services.seats_with_status().get(pk='A01')
        self.assertEqual(services.status_of(seat), 'pending')

        result = services.process_scan(self.entry_qr(booking), staff=self.gate)
        self.assertTrue(result.ok, result.message)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.ACTIVE)
        self.assertEqual(services.status_of(services.seats_with_status().get(pk='A01')), 'active')

        result = services.process_scan(self.exit_qr(booking), staff=self.gate)
        self.assertTrue(result.ok, result.message)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.RELEASED)
        self.assertEqual(booking.end_reason, Booking.EndReason.EXITED)
        self.assertEqual(services.status_of(services.seats_with_status().get(pk='A01')), 'released')
        self.assertEqual(ScanLog.objects.filter(result='accepted').count(), 2)

    def test_one_open_booking_per_student_and_per_seat(self):
        services.book_seat(self.alice, 'A01')
        with self.assertRaises(services.BookingError) as ctx:
            services.book_seat(self.alice, 'A02')
        self.assertEqual(ctx.exception.code, 'already_booked')
        with self.assertRaises(services.BookingError) as ctx:
            services.book_seat(self.bob, 'A01')
        self.assertEqual(ctx.exception.code, 'seat_taken')

    def test_db_level_lock_prevents_double_booking(self):
        services.book_seat(self.alice, 'A01')
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            Booking.objects.create(student=self.bob, seat=self.seat1, entry_deadline=timezone.now(),
                                   open_seat_lock='A01', open_student_lock=self.bob.pk)

    def test_out_of_service_seat_and_blocked_student(self):
        self.seat2.is_active = False
        self.seat2.save()
        with self.assertRaises(services.BookingError):
            services.book_seat(self.alice, 'A02')
        self.bob.is_blocked = True
        self.bob.save()
        with self.assertRaises(services.BookingError):
            services.book_seat(self.bob, 'A01')

    def test_cancel_pending_but_not_active(self):
        booking = services.book_seat(self.alice, 'A01')
        services.cancel_booking(booking)
        booking.refresh_from_db()
        self.assertEqual(booking.end_reason, Booking.EndReason.CANCELLED)
        # cancelled QR can no longer be used
        result = services.process_scan(self.entry_qr(booking), staff=self.gate)
        self.assertFalse(result.ok)

        booking = services.book_seat(self.alice, 'A01')
        services.process_scan(self.entry_qr(booking), staff=self.gate)
        booking.refresh_from_db()
        with self.assertRaises(services.BookingError):
            services.cancel_booking(booking)


class QRSecurityTests(EngineTestCase):
    def test_qr_is_single_use(self):
        booking = services.book_seat(self.alice, 'A01')
        value = self.entry_qr(booking)
        self.assertTrue(services.process_scan(value, staff=self.gate).ok)
        second = services.process_scan(value, staff=self.gate)
        self.assertFalse(second.ok)
        self.assertIn('already been used', second.message)

    def test_tampered_or_foreign_qr_rejected_without_state_change(self):
        booking = services.book_seat(self.alice, 'A01')
        value = self.entry_qr(booking)
        tampered = value[:-2] + ('AA' if not value.endswith('AA') else 'BB')
        result = services.process_scan(tampered, staff=self.gate)
        self.assertFalse(result.ok)
        forged = signing.dumps({'t': 'x', 'b': booking.pk, 'p': 'entry', 'n': 'y'}, salt='other')
        self.assertFalse(services.process_scan(forged, staff=self.gate).ok)
        self.assertFalse(services.process_scan('hello world', staff=self.gate).ok)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PENDING)  # SRS 2.2.4.2
        self.assertEqual(ScanLog.objects.filter(result='rejected').count(), 3)

    def test_wrong_nonce_rejected(self):
        booking = services.book_seat(self.alice, 'A01')
        token = booking.qr_tokens.get()
        payload = {'t': str(token.id), 'b': booking.pk, 'p': 'entry', 'n': 'guessed', 'e': None}
        result = services.process_scan(signing.dumps(payload, salt=qr.SALT, compress=True))
        self.assertFalse(result.ok)

    def test_exit_qr_cannot_be_used_for_entry_of_other_booking(self):
        booking = services.book_seat(self.alice, 'A01')
        services.process_scan(self.entry_qr(booking), staff=self.gate)
        exit_value = self.exit_qr(booking)
        services.process_scan(exit_value, staff=self.gate)
        self.assertFalse(services.process_scan(exit_value, staff=self.gate).ok)

    def test_qr_image_generated(self):
        booking = services.book_seat(self.alice, 'A01')
        self.assertTrue(qr.qr_png_data_uri(self.entry_qr(booking)).startswith('data:image/png;base64,'))


class ExpiryAndWaitlistTests(EngineTestCase):
    def test_qr_expires_after_ten_minutes_and_seat_is_released(self):
        booking = services.book_seat(self.alice, 'A01')
        later = timezone.now() + timedelta(minutes=10, seconds=5)
        self.assertEqual(services.sweep(later), 1)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.RELEASED)
        self.assertEqual(booking.end_reason, Booking.EndReason.QR_EXPIRED)
        self.assertTrue(Notification.objects.filter(user=self.alice.user, title='Booking expired').exists())
        # seat is bookable again
        services.book_seat(self.bob, 'A01', now=later)

    def test_not_expired_before_deadline(self):
        services.book_seat(self.alice, 'A01')
        self.assertEqual(services.sweep(timezone.now() + timedelta(minutes=9, seconds=50)), 0)

    def test_late_scan_rejected_and_releases(self):
        booking = services.book_seat(self.alice, 'A01')
        later = timezone.now() + timedelta(minutes=11)
        result = services.process_scan(self.entry_qr(booking), staff=self.gate, now=later)
        self.assertFalse(result.ok)
        self.assertIn('expired', result.message)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.RELEASED)

    @override_settings(SLMS={**settings.SLMS, 'MAX_SESSION_HOURS': 2})
    def test_forgotten_exit_closed_after_session_limit(self):
        booking = services.book_seat(self.alice, 'A01')
        services.process_scan(self.entry_qr(booking), staff=self.gate)
        self.assertEqual(services.sweep(timezone.now() + timedelta(hours=1)), 0)
        self.assertEqual(services.sweep(timezone.now() + timedelta(hours=2, minutes=1)), 1)
        booking.refresh_from_db()
        self.assertEqual(booking.end_reason, Booking.EndReason.SESSION_TIMEOUT)

    def test_waitlist_notified_on_release(self):
        services.book_seat(self.alice, 'A01')
        b2 = services.book_seat(self.bob, 'A02')
        entry = services.join_waitlist(self.carol, self.zone)
        self.assertEqual(services.waitlist_position(entry), 1)
        services.cancel_booking(b2)
        entry.refresh_from_db()
        self.assertEqual(entry.status, Waitlist.Status.NOTIFIED)
        self.assertEqual(entry.offered_seat_id, 'A02')
        self.assertTrue(Notification.objects.filter(user=self.carol.user, title__contains='A02').exists())
        services.book_seat(self.carol, 'A02')
        entry.refresh_from_db()
        self.assertEqual(entry.status, Waitlist.Status.FULFILLED)

    def test_cannot_join_waitlist_when_seats_free(self):
        with self.assertRaises(services.BookingError):
            services.join_waitlist(self.carol, self.zone)

    def test_scheduler_job_writes_heartbeat(self):
        services.book_seat(self.alice, 'A01')
        with mock.patch('library.services.timezone.now',
                        return_value=timezone.now() + timedelta(minutes=11)):
            released = run_sweep_job()
        self.assertEqual(released, 1)
        self.assertTrue(SchedulerHeartbeat.objects.filter(job='sweep').exists())


class ApiTests(EngineTestCase):
    def setUp(self):
        super().setUp()
        Book.objects.create(title='Operating System Concepts', branch=CSE, semester=self.alice.semester)
        Book.objects.create(title='Common Book', branch='', semester=self.alice.semester)
        Book.objects.create(title='Other Branch', branch='Civil Engineering', semester=self.alice.semester)
        self.admin = User.objects.create_user('admin', password='Admin@2026', role=User.Role.ADMIN)

    def client_for(self, username, password):
        cache.clear()  # reset the login rate limit between test logins
        client = APIClient()
        res = client.post('/api/auth/login/', {'username': username, 'password': password}, format='json')
        client.credentials(HTTP_AUTHORIZATION='Bearer ' + res.data['access'])
        return client

    def test_student_api_flow(self):
        api = self.client_for('102303001', 'Student@2026')
        seat_map = api.get('/api/seat-map/').data
        self.assertEqual(len(seat_map['seats']), 2)
        self.assertEqual(seat_map['counts']['free'], 2)
        self.assertNotIn('booked_by', seat_map['seats'][0])  # privacy

        res = api.post('/api/bookings/', {'seat_id': 'A01'}, format='json')
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data['qr']['purpose'], 'entry')
        self.assertTrue(res.data['qr']['image'].startswith('data:image/png'))

        current = api.get('/api/bookings/current/').data['booking']
        self.assertEqual(current['seat_id'], 'A01')
        self.assertEqual(api.post('/api/bookings/', {'seat_id': 'A02'}, format='json').status_code, 409)

        gate = self.client_for('gate', 'Gate@2026')
        scan = gate.post('/api/gate/scan/', {'token': current['qr']['token']}, format='json').data
        self.assertTrue(scan['ok'])
        self.assertEqual(scan['seat_id'], 'A01')

        current = api.get('/api/bookings/current/').data['booking']
        self.assertEqual(current['status'], 'active')
        self.assertEqual(current['qr']['purpose'], 'exit')

    def test_seat_map_amenity_filter(self):
        from .models import Amenity
        power = Amenity.objects.create(code='power', label='Power outlet')
        self.seat2.amenities.add(power)
        api = self.client_for('102303001', 'Student@2026')
        seats = api.get('/api/seat-map/?amenity=power').data['seats']
        self.assertEqual([s['seat_id'] for s in seats], ['A02'])

    def test_my_books_by_branch_and_semester(self):
        api = self.client_for('102303001', 'Student@2026')
        data = api.get('/api/books/mine/').data
        titles = {b['title'] for b in data['books']}
        self.assertEqual(titles, {'Operating System Concepts', 'Common Book'})
        self.assertEqual(data['branch'], CSE)

    def test_role_permissions(self):
        student = self.client_for('102303001', 'Student@2026')
        self.assertEqual(student.post('/api/gate/scan/', {'token': 'x'}, format='json').status_code, 403)
        self.assertEqual(student.get('/api/admin/dashboard/').status_code, 403)
        gate = self.client_for('gate', 'Gate@2026')
        self.assertEqual(gate.get('/api/admin/dashboard/').status_code, 403)
        self.assertEqual(gate.post('/api/bookings/', {'seat_id': 'A01'}, format='json').status_code, 403)

    def test_admin_dashboard_and_force_release(self):
        booking = services.book_seat(self.alice, 'A01')
        services.process_scan(self.entry_qr(booking), staff=self.gate)
        admin = self.client_for('admin', 'Admin@2026')
        data = admin.get('/api/admin/dashboard/').data
        self.assertEqual(data['summary']['active'], 1)
        self.assertEqual(data['summary']['utilisation_pct'], 50)
        self.assertEqual(len(data['heatmap']['grid']), 7)
        self.assertEqual(sum(map(sum, data['heatmap']['grid'])), 1)
        seat_map = admin.get('/api/seat-map/').data
        self.assertEqual(next(s for s in seat_map['seats'] if s['seat_id'] == 'A01')['booked_by'],
                         '102303001')
        self.assertEqual(admin.post('/api/admin/seats/A01/release/').status_code, 200)
        booking.refresh_from_db()
        self.assertEqual(booking.end_reason, Booking.EndReason.ADMIN)

    def test_anomaly_flagged_after_repeated_rejections(self):
        booking = services.book_seat(self.alice, 'A01')
        value = self.entry_qr(booking)
        services.process_scan(value, staff=self.gate)
        for _ in range(3):
            services.process_scan(value, staff=self.gate)
        admin = self.client_for('admin', 'Admin@2026')
        anomalies = admin.get('/api/admin/dashboard/').data['anomalies']
        self.assertEqual(anomalies[0]['roll_no'], '102303001')

    def test_health_is_public(self):
        res = APIClient().get('/api/health/')
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data['database'])
