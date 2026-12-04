from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import BranchCode, Student, User
from library import services
from library.models import Amenity, Book, Booking, Seat, Zone

from . import assistant, booksearch, insights, llm, recommender, triage
from .models import ChatMessage, IssueReport

CSE = 'Computer Science and Engineering'
NO_AI = {'ENABLED': True, 'API_KEY': '', 'BASE_URL': 'http://llm.invalid', 'MODELS': ['m1', 'm2'],
         'REQUEST_TIMEOUT': 5, 'TOTAL_TIMEOUT': 10}
WITH_AI = {**NO_AI, 'API_KEY': 'test-key'}


def make_student(roll, name='Student'):
    user = User.objects.create_user(roll, password='Student@2026')
    return Student.objects.create(roll_no=roll, user=user, name=name)


@override_settings(SLMS_AI=NO_AI)
class SmartTestCase(TestCase):
    def setUp(self):
        cache.clear()
        BranchCode.objects.create(code='03', branch=CSE)
        self.power = Amenity.objects.create(code='power', label='Power outlet')
        self.window = Amenity.objects.create(code='window', label='Near window')
        self.zone_a = Zone.objects.create(code='A', name='Silent Reading Hall', description='Silent')
        self.zone_d = Zone.objects.create(code='D', name='Group Study Area', display_order=3)
        for row in range(1, 4):
            for col in range(1, 4):
                Seat.objects.create(seat_id=f'A{(row - 1) * 3 + col:02d}', zone=self.zone_a, row=row, col=col)
                Seat.objects.create(seat_id=f'D{(row - 1) * 3 + col:02d}', zone=self.zone_d, row=row, col=col)
        Seat.objects.get(pk='A09').amenities.add(self.power)
        Seat.objects.get(pk='D01').amenities.add(self.power, self.window)
        self.alice = make_student('102303001', 'Alice')
        self.bob = make_student('102303002', 'Bob')
        self.admin = User.objects.create_user('admin', password='Admin@2026', role=User.Role.ADMIN)
        Book.objects.create(title='Operating System Concepts', author='Silberschatz', course_code='OS',
                            semester=4, keywords='processes, threads, scheduling, memory management')
        Book.objects.create(title='Database System Concepts', author='Korth', course_code='DBMS',
                            semester=4, keywords='sql, normalization, transactions, indexing')
        Book.objects.create(title='Introduction to Algorithms', author='Cormen', course_code='Algorithms',
                            semester=4, keywords='graphs, dynamic programming, greedy, sorting')
        booksearch.invalidate()

    def client_for(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client


class RecommenderTests(SmartTestCase):
    def test_amenity_request_ranks_matching_seat_first(self):
        result = recommender.recommend(self.alice, amenities=['power'])
        self.assertIn(result['recommendations'][0]['seat_id'], ('A09', 'D01'))
        self.assertIn('Has power outlet', result['recommendations'][0]['reasons'])

    def test_quiet_neighbourhood_preferred(self):
        services.book_seat(self.bob, 'A05')  # centre of zone A — every A seat is next to it
        result = recommender.recommend(self.alice, zone=None, count=3)
        self.assertEqual(result['recommendations'][0]['zone'], 'D')
        self.assertNotIn('A05', [r['seat_id'] for r in result['recommendations']])

    def test_picks_are_not_adjacent(self):
        recs = recommender.recommend(self.alice, zone='A', count=3)['recommendations']
        seats = {s.seat_id: s for s in Seat.objects.filter(pk__in=[r['seat_id'] for r in recs])}
        for a in recs:
            for b in recs:
                if a is not b:
                    sa, sb = seats[a['seat_id']], seats[b['seat_id']]
                    self.assertFalse(abs(sa.row - sb.row) <= 1 and abs(sa.col - sb.col) <= 1)

    def test_parse_preferences(self):
        self.assertEqual(recommender.parse_preferences('a quiet seat with a charger near the window'),
                         ('A', ['power', 'window']))
        self.assertEqual(recommender.parse_preferences('group table for friends')[0], 'D')


class BookSearchTests(SmartTestCase):
    def test_topic_and_typo_search(self):
        self.assertEqual(booksearch.search('graph algorithms')[0][0].title, 'Introduction to Algorithms')
        self.assertEqual(booksearch.search('operting systms')[0][0].title, 'Operating System Concepts')
        self.assertEqual(booksearch.search('books about sql')[0][0].title, 'Database System Concepts')

    def test_index_refreshes_on_new_book(self):
        booksearch.search('graphs')
        Book.objects.create(title='Computer Networking', author='Kurose', course_code='Networks', semester=5,
                            keywords='tcp ip, routing, protocols')
        self.assertEqual(booksearch.search('tcp routing')[0][0].title, 'Computer Networking')

    def test_api(self):
        res = self.client_for(self.alice.user).get('/api/smart/books/search/', {'q': 'sql'})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['results'][0]['title'], 'Database System Concepts')
        book_id = res.data['results'][0]['id']
        res = self.client_for(self.alice.user).get(f'/api/smart/books/{book_id}/similar/')
        self.assertEqual(res.status_code, 200)


class InsightsTests(SmartTestCase):
    def _session(self, student, days_ago, hour=10, hours=2.0, seat='A01'):
        start = timezone.now().replace(hour=hour, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)
        return Booking.objects.create(student=student, seat_id=seat, created_at=start, entry_deadline=start,
                                      checked_in_at=start, ended_at=start + timedelta(hours=hours),
                                      status=Booking.Status.RELEASED, end_reason=Booking.EndReason.EXITED)

    def test_streak_hours_and_badges(self):
        for d in (1, 2, 3):
            self._session(self.alice, d, hour=8, hours=3.5)
        data = insights.student_insights(self.alice)
        self.assertEqual(data['streak']['longest'], 3)
        self.assertEqual(data['streak']['current'], 3)
        self.assertAlmostEqual(data['totals']['hours'], 10.5)
        earned = {b['code'] for b in data['badges'] if b['earned']}
        self.assertTrue({'first_session', 'streak_3', 'deep_focus'} <= earned)
        self.assertNotIn('streak_7', earned)

    def test_rule_tip_without_ai(self):
        tip = insights.study_tip(self.alice)
        self.assertEqual(tip['source'], 'rules')
        self.assertTrue(tip['tip'])

    def test_insights_api_student_only(self):
        self.assertEqual(self.client_for(self.alice.user).get('/api/smart/insights/').status_code, 200)
        self.assertEqual(self.client_for(self.admin).get('/api/smart/insights/').status_code, 403)


class TriageTests(SmartTestCase):
    def test_rules(self):
        self.assertEqual(triage.rule_triage('Socket is sparking and smells like burning')['priority'], 'high')
        self.assertEqual(triage.rule_triage('Socket is sparking')['category'], 'safety')
        self.assertEqual(triage.rule_triage('My chair is broken and wobbly')['category'], 'seat')
        self.assertEqual(triage.rule_triage('People are talking loudly')['priority'], 'low')
        self.assertEqual(triage.rule_triage('Wi-Fi keeps dropping')['category'], 'network')

    def test_report_flow_and_admin_alert(self):
        client = self.client_for(self.alice.user)
        res = client.post('/api/smart/issues/', {'text': 'There is smoke near the socket!', 'seat_id': 'a09'},
                          format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['priority'], 'high')
        self.assertEqual(res.data['seat'], 'A09')
        self.assertTrue(self.admin.notifications.filter(title__startswith='High-priority').exists())
        # students only see their own reports, admins see everything with the reporter's name
        self.assertEqual(len(self.client_for(self.bob.user).get('/api/smart/issues/').data), 0)
        admin_list = self.client_for(self.admin).get('/api/smart/issues/?status=open').data
        self.assertEqual(admin_list[0]['reporter_name'], 'Alice (102303001)')
        issue_id = admin_list[0]['id']
        self.assertEqual(self.client_for(self.alice.user).patch(f'/api/smart/issues/{issue_id}/',
                                                                {'status': 'resolved'}).status_code, 403)
        res = self.client_for(self.admin).patch(f'/api/smart/issues/{issue_id}/',
                                                {'status': 'resolved', 'resolution_note': 'Socket replaced'},
                                                format='json')
        self.assertEqual(res.data['status'], 'resolved')
        self.assertTrue(self.alice.user.notifications.filter(title__contains='resolved').exists())

    def test_unknown_seat_rejected(self):
        res = self.client_for(self.alice.user).post('/api/smart/issues/', {'text': 'Chair broken', 'seat_id': 'Z99'},
                                                    format='json')
        self.assertEqual(res.status_code, 400)

    @override_settings(SLMS_AI=WITH_AI)
    def test_ai_refinement_never_downgrades_safety(self):
        issue = IssueReport.objects.create(text='smoke from socket', category='safety', priority='high',
                                           triaged_by='rules')
        with mock.patch('smart.triage.llm.complete_json',
                        return_value=({'category': 'safety', 'priority': 'low', 'summary': 'Smoke at socket',
                                       'suggested_action': 'Check it'}, 'test-model')):
            triage._refine(issue.pk)
        issue.refresh_from_db()
        self.assertEqual(issue.priority, 'high')
        self.assertEqual(issue.triaged_by, 'test-model')


class OfflineAssistantTests(SmartTestCase):
    def ask(self, user, text):
        return self.client_for(user).post('/api/assistant/chat/', {'message': text}, format='json')

    def test_free_seats(self):
        res = self.ask(self.alice.user, 'How many seats are free?')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['mode'], 'offline')
        self.assertIn('18 seats free', res.data['reply'])

    def test_recommendation_adds_book_buttons(self):
        res = self.ask(self.alice.user, 'find me a seat with a charger')
        types = {a['type'] for a in res.data['actions']}
        self.assertEqual(types, {'book_seat'})
        self.assertIn(res.data['actions'][0]['seat_id'], ('A09', 'D01'))

    def test_book_and_cancel_are_proposals_only(self):
        res = self.ask(self.alice.user, 'book seat A03 please')
        self.assertEqual(res.data['actions'][0], {
            'type': 'book_seat', 'seat_id': 'A03', 'label': 'Book seat A03',
            'detail': 'Silent Reading Hall · QR valid 10 min after booking'})
        self.assertFalse(Booking.objects.exists())  # nothing booked until the user confirms
        services.book_seat(self.alice, 'A03')
        res = self.ask(self.alice.user, 'cancel my booking')
        self.assertEqual(res.data['actions'][0]['type'], 'cancel_booking')
        self.assertTrue(Booking.objects.get().is_open)

    def test_taken_seat_not_offered(self):
        services.book_seat(self.bob, 'A03')
        res = self.ask(self.alice.user, 'book seat A03')
        self.assertEqual(res.data['actions'], [])
        self.assertIn('not free', res.data['reply'])

    def test_book_search(self):
        res = self.ask(self.alice.user, 'any book about sql?')
        self.assertIn('Database System Concepts', res.data['reply'])

    def test_history_saved_and_cleared(self):
        self.ask(self.alice.user, 'hello')
        client = self.client_for(self.alice.user)
        history = client.get('/api/assistant/history/').data
        self.assertEqual([m['role'] for m in history['messages']], ['user', 'assistant'])
        self.assertFalse(history['ai_enabled'])
        client.delete('/api/assistant/history/')
        self.assertFalse(ChatMessage.objects.exists())

    def test_gate_staff_cannot_propose_bookings(self):
        gate = User.objects.create_user('gate', password='Gate@2026', role=User.Role.GATE_STAFF)
        res = self.ask(gate, 'book seat A01')
        self.assertEqual(res.data['actions'], [])


def _llm_reply(content=None, tool_calls=None, model='test-model'):
    message = {'role': 'assistant', 'content': content, 'tool_calls': tool_calls}
    return {'model': model, 'message': message, 'clean': llm._clean_message(message)}


@override_settings(SLMS_AI=WITH_AI)
class OnlineAssistantTests(SmartTestCase):
    def test_tool_loop(self):
        calls = [
            _llm_reply(tool_calls=[{'id': 'c1', 'function': {
                'name': 'seat_availability', 'arguments': '{"zone": "silent"}'}}]),
            _llm_reply(content='**9 seats** are free in the Silent Reading Hall.'),
        ]
        with mock.patch('smart.assistant.llm.chat', side_effect=calls) as chat:
            out = assistant.respond(self.alice.user, 'free seats in silent zone?')
        self.assertEqual(out['mode'], 'ai')
        self.assertEqual(out['tools'], ['seat_availability'])
        tool_msg = chat.call_args_list[1].args[0][-1]
        self.assertEqual(tool_msg['role'], 'tool')
        self.assertIn('"free": 9', tool_msg['content'])

    def test_admin_only_tools_hidden_from_students(self):
        calls = [_llm_reply(tool_calls=[{'id': 'c1', 'function': {'name': 'admin_overview', 'arguments': '{}'}}]),
                 _llm_reply(content='Sorry.')]
        with mock.patch('smart.assistant.llm.chat', side_effect=calls) as chat:
            assistant.respond(self.alice.user, 'show admin overview')
        names = {t['function']['name'] for t in chat.call_args_list[0].kwargs['tools']}
        self.assertNotIn('admin_overview', names)
        self.assertIn('not available', chat.call_args_list[1].args[0][-1]['content'])

    def test_falls_back_offline_when_models_busy(self):
        with mock.patch('smart.assistant.llm.chat', side_effect=llm.LLMUnavailable('429')):
            out = assistant.respond(self.alice.user, 'how many seats are free')
        self.assertEqual(out['mode'], 'offline')
        self.assertIn('seats free', out['reply'])

    def test_model_list_fallback(self):
        busy = mock.Mock(status_code=429, json=lambda: {'error': {'message': 'rate limited'}})
        ok = mock.Mock(status_code=200, json=lambda: {'model': 'm2', 'choices': [
            {'message': {'role': 'assistant', 'content': 'hi'}}]})
        with mock.patch('smart.llm.requests.post', side_effect=[busy, ok]) as post:
            result = llm.chat([{'role': 'user', 'content': 'hi'}])
        self.assertEqual(result['model'], 'm2')
        self.assertEqual(post.call_count, 2)

    def test_lenient_json(self):
        self.assertEqual(llm._loads_lenient('```json\n{"a": [1, 2]"}\n```'), {'a': [1, 2]})
        self.assertEqual(llm._loads_lenient('{"a": 1,}'), {'a': 1})
