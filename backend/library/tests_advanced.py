"""Tests for real-time updates, notifications, forecasting and reports."""
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest import mock

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import BranchCode, Student, User
from slms.asgi import application

from . import forecast, notifications, qr, services
from .models import AuditEvent, Booking, ForecastModel, Notification, PushSubscription, Seat, Zone
from .reports import _cell

CSE = 'Computer Science and Engineering'
LOCMEM = 'django.core.mail.backends.locmem.EmailBackend'


def make_world():
    BranchCode.objects.get_or_create(code='03', defaults={'branch': CSE})
    zone = Zone.objects.create(code='A', name='Silent Reading Hall')
    Seat.objects.create(seat_id='A01', zone=zone, row=1, col=1)
    Seat.objects.create(seat_id='A02', zone=zone, row=1, col=2)
    user = User.objects.create_user('102303001', password='Student@2026', email='alice@example.edu')
    student = Student.objects.create(roll_no='102303001', user=user, name='Alice')
    gate = User.objects.create_user('gate', password='Gate@2026', role=User.Role.GATE_STAFF)
    admin = User.objects.create_user('admin', password='Admin@2026', role=User.Role.ADMIN)
    return student, gate, admin


def login(username, password):
    cache.clear()  # reset the login rate limit between test logins
    client = APIClient()
    res = client.post('/api/auth/login/', {'username': username, 'password': password}, format='json')
    client.credentials(HTTP_AUTHORIZATION='Bearer ' + res.data['access'])
    return client


class RealtimeBroadcastTests(TestCase):
    def setUp(self):
        self.student, self.gate, self.admin = make_world()
        self.layer = get_channel_layer()

    def _listen(self, group):
        channel = async_to_sync(self.layer.new_channel)()
        async_to_sync(self.layer.group_add)(group, channel)
        return channel

    def _drain(self, channel):
        messages = []
        while True:
            try:
                messages.append(async_to_sync(self.layer.receive)(channel))
            except Exception:  # noqa: BLE001
                break
            if len(messages) > 20:
                break
        return messages

    def test_booking_broadcasts_seat_and_user_events_after_commit(self):
        seats = self._listen('seats')
        user = self._listen(f'user.{self.student.user_id}')
        with self.captureOnCommitCallbacks(execute=True):
            services.book_seat(self.student, 'A01')
        seat_msg = async_to_sync(self.layer.receive)(seats)['payload']
        self.assertEqual(seat_msg['type'], 'seat')
        self.assertEqual(seat_msg['seat']['seat_id'], 'A01')
        self.assertEqual(seat_msg['seat']['status'], 'pending')
        self.assertNotIn('booked_by', seat_msg['seat'])  # no personal data on the public channel
        user_msg = async_to_sync(self.layer.receive)(user)['payload']
        self.assertEqual(user_msg['type'], 'booking')

    def test_nothing_sent_when_transaction_rolls_back(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            services.book_seat(self.student, 'A01')
        self.assertTrue(callbacks)  # deferred, never sent inline


class WebSocketConsumerTests(TransactionTestCase):
    def setUp(self):
        self.student, self.gate, self.admin = make_world()

    async def _connect(self):
        communicator = WebsocketCommunicator(application, '/ws/live/', headers=[(b'origin', b'http://localhost')])
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        return communicator

    def test_auth_with_jwt_then_receive_group_messages(self):
        token = str(AccessToken.for_user(self.admin))

        async def scenario():
            ws = await self._connect()
            await ws.send_json_to({'type': 'auth', 'token': token})
            ready = await ws.receive_json_from(timeout=3)
            self.assertEqual(ready['type'], 'ready')
            self.assertIn('dashboard', ready['groups'])
            await get_channel_layer().group_send('seats', {'type': 'forward', 'payload': {'type': 'seat', 'x': 1}})
            message = await ws.receive_json_from(timeout=3)
            self.assertEqual(message, {'type': 'seat', 'x': 1})
            await ws.send_json_to({'type': 'ping'})
            self.assertEqual((await ws.receive_json_from(timeout=3))['type'], 'pong')
            await ws.disconnect()

        async_to_sync(scenario)()

    def test_bad_token_closes_socket(self):
        async def scenario():
            ws = await self._connect()
            await ws.send_json_to({'type': 'auth', 'token': 'not-a-jwt'})
            self.assertEqual((await ws.receive_json_from(timeout=3))['type'], 'auth_failed')
            closed = await ws.receive_output(timeout=3)
            self.assertEqual(closed['type'], 'websocket.close')
            self.assertEqual(closed['code'], 4401)

        async_to_sync(scenario)()

    def test_student_not_in_dashboard_group(self):
        token = str(AccessToken.for_user(self.student.user))

        async def scenario():
            ws = await self._connect()
            await ws.send_json_to({'type': 'auth', 'token': token})
            ready = await ws.receive_json_from(timeout=3)
            self.assertNotIn('dashboard', ready['groups'])
            await ws.disconnect()

        async_to_sync(scenario)()


@override_settings(EMAIL_BACKEND=LOCMEM)
class NotificationDeliveryTests(TestCase):
    def setUp(self):
        self.student, self.gate, self.admin = make_world()
        self.user = self.student.user

    def test_email_sent_and_push_skipped_without_subscription(self):
        n = notifications.notify(self.user, 'Seat A01 is now free', 'Book it now.', url='/seats')
        notifications.deliver(n.pk)
        n.refresh_from_db()
        self.assertEqual(n.email_status, Notification.Delivery.SENT)
        self.assertEqual(n.push_status, Notification.Delivery.SKIPPED)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Seat A01 is now free', mail.outbox[0].subject)
        self.assertIn('/seats', mail.outbox[0].body)

    def test_opt_out_respected(self):
        self.user.notify_email = False
        self.user.save()
        n = notifications.notify(self.user, 'Hello')
        notifications.deliver(n.pk)
        n.refresh_from_db()
        self.assertEqual(n.email_status, Notification.Delivery.SKIPPED)
        self.assertEqual(len(mail.outbox), 0)

    @mock.patch('library.notifications.get_vapid_keys', return_value={'public': 'p', 'private': 'k'})
    @mock.patch('pywebpush.webpush')
    def test_web_push_sent_and_gone_endpoint_removed(self, webpush, _keys):
        from pywebpush import WebPushException

        PushSubscription.objects.create(user=self.user, endpoint='https://push.example/ok', p256dh='a', auth='b')
        gone = PushSubscription.objects.create(user=self.user, endpoint='https://push.example/gone',
                                               p256dh='a', auth='b')

        def fake(subscription_info, **kwargs):
            if subscription_info['endpoint'].endswith('gone'):
                raise WebPushException('gone', response=mock.Mock(status_code=410))

        webpush.side_effect = fake
        n = notifications.notify(self.user, 'Booking expired')
        notifications.deliver(n.pk)
        n.refresh_from_db()
        self.assertEqual(n.push_status, Notification.Delivery.SENT)
        self.assertFalse(PushSubscription.objects.filter(pk=gone.pk).exists())

    def test_reminder_before_qr_expiry_sent_once(self):
        booking = services.book_seat(self.student, 'A01')
        almost = booking.entry_deadline - timedelta(minutes=2)
        self.assertEqual(services.send_reminders(almost), 1)
        self.assertEqual(services.send_reminders(almost + timedelta(seconds=30)), 0)
        self.assertTrue(Notification.objects.filter(user=self.user, title__contains='left to reach').exists())

    def test_session_end_warning(self):
        booking = services.book_seat(self.student, 'A01')
        services.process_scan(qr.encode_token(booking.qr_tokens.get()), staff=self.gate)
        booking.refresh_from_db()
        soon = services.session_end(booking) - timedelta(minutes=10)
        self.assertEqual(services.send_reminders(soon), 1)
        self.assertTrue(Notification.objects.filter(title='Your session ends soon').exists())

    def test_push_subscription_api_and_preferences(self):
        api = login('102303001', 'Student@2026')
        self.assertEqual(api.post('/api/push/subscriptions/', {'endpoint': 'http://insecure', 'keys': {}},
                                  format='json').status_code, 400)
        res = api.post('/api/push/subscriptions/', {
            'endpoint': 'https://fcm.googleapis.com/fcm/send/abc', 'keys': {'p256dh': 'x', 'auth': 'y'}},
            format='json')
        self.assertEqual(res.status_code, 201)
        self.assertEqual(self.user.push_subscriptions.count(), 1)
        res = api.patch('/api/auth/preferences/', {'notify_push': False, 'email': 'new@example.edu'},
                        format='json')
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.data['notify_push'])
        self.assertEqual(res.data['email'], 'new@example.edu')


class ForecastTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tmp = tempfile.mkdtemp()
        with override_settings(VAR_DIR=Path(cls.tmp)):
            call_command('seed_demo', history=24, demo_students=40, stdout=open('/dev/null', 'w'))

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_utilisation_is_bounded(self):
        today = timezone.localdate()
        util = forecast.hourly_utilisation(today - timedelta(days=3), today - timedelta(days=1))
        self.assertTrue(util)
        self.assertTrue(all(0 <= v <= 100 for v in util.values()))
        self.assertGreater(max(util.values()), 5)

    def test_train_evaluate_and_forecast(self):
        with override_settings(VAR_DIR=Path(self.tmp)):
            record = forecast.train()
            self.assertTrue(Path(record.file_path).exists())
            self.assertIsNotNone(record.mae_pct)
            self.assertIsNotNone(record.baseline_mae_pct)
            self.assertLess(record.mae_pct, 25)
            self.assertAlmostEqual(sum(record.feature_importance.values()), 1.0, delta=0.01)
            data = forecast.forecast_day()
        self.assertEqual(len(data['zones']), 4)
        zone = data['zones'][0]
        self.assertEqual(zone['method'], 'model')
        self.assertEqual(len(zone['hours']), len(forecast.hours()))
        for point in zone['hours']:
            self.assertLessEqual(point['low_pct'], point['predicted_pct'])
            self.assertLessEqual(point['predicted_pct'], point['high_pct'])
        self.assertEqual(ForecastModel.objects.filter(is_active=True).count(), 1)

    def test_not_enough_history(self):
        with mock.patch.object(forecast, 'first_data_day', return_value=timezone.localdate()):
            with self.assertRaises(forecast.NotEnoughData):
                forecast.build_dataset()

    def test_forecast_api_and_bounds(self):
        api = login('102303520', 'Student@2026')
        self.assertEqual(api.get('/api/forecast/').status_code, 200)
        far = (timezone.localdate() + timedelta(days=30)).isoformat()
        self.assertEqual(api.get(f'/api/forecast/?date={far}').status_code, 400)
        self.assertEqual(api.post('/api/admin/forecast/train/').status_code, 403)


class ReportTests(TestCase):
    def setUp(self):
        self.student, self.gate, self.admin = make_world()
        booking = services.book_seat(self.student, 'A01')
        services.process_scan(qr.encode_token(booking.qr_tokens.get()), staff=self.gate)
        self.api = login('admin', 'Admin@2026')

    def test_csv_injection_neutralised(self):
        self.assertEqual(_cell('=HYPERLINK("x")'), '\'=HYPERLINK("x")')
        self.assertEqual(_cell('+91 98765'), "'+91 98765")
        self.assertEqual(_cell('A01'), 'A01')

    def test_bookings_and_scans_csv(self):
        res = self.api.get('/api/admin/reports/bookings.csv')
        self.assertEqual(res.status_code, 200)
        body = b''.join(res.streaming_content).decode('utf-8-sig')
        self.assertIn('booking_id,booked_at,roll_no', body.splitlines()[0])
        self.assertIn('102303001', body)
        scans = b''.join(self.api.get('/api/admin/reports/scans.csv').streaming_content).decode('utf-8-sig')
        self.assertIn('entry,accepted', scans)

    def test_usage_pdf(self):
        res = self.api.get('/api/admin/reports/usage.pdf')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'application/pdf')
        self.assertTrue(res.content.startswith(b'%PDF'))

    def test_range_validation_and_permissions(self):
        self.assertEqual(self.api.get('/api/admin/reports/bookings.csv?from=2026-05-01&to=2026-04-01').status_code,
                         400)
        self.assertEqual(self.api.get('/api/admin/dashboard/?from=2020-01-01&to=2026-01-01').status_code, 400)
        self.assertEqual(self.api.get('/api/admin/reports/nope.csv').status_code, 404)
        student = login('102303001', 'Student@2026')
        self.assertEqual(student.get('/api/admin/reports/bookings.csv').status_code, 403)

    def test_dashboard_range(self):
        today = timezone.localdate().isoformat()
        data = self.api.get(f'/api/admin/dashboard/?from={today}&to={today}').data
        self.assertEqual(data['range']['days'], 1)
        self.assertEqual(data['period']['bookings'], 1)
        self.assertEqual(len(data['daily']), 1)

    def test_audit_trail(self):
        self.api.post('/api/admin/seats/A01/release/')
        self.api.get('/api/admin/reports/audit.csv')
        actions = set(AuditEvent.objects.values_list('action', flat=True))
        self.assertTrue({'auth.login', 'seat.released_by_admin', 'report.exported'} <= actions)
        APIClient().post('/api/auth/login/', {'username': 'admin', 'password': 'wrong'}, format='json')
        self.assertTrue(AuditEvent.objects.filter(action='auth.login_failed', target='admin').exists())
        self.assertEqual(Booking.objects.get(seat_id='A01').end_reason, Booking.EndReason.ADMIN)
