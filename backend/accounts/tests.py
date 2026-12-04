from datetime import date

from django.core.exceptions import ValidationError
from django.test import TestCase
from rest_framework.test import APIClient

from .models import BranchCode, Student, User
from .roll_number import parse_roll_number, validate_roll_number, year_and_semester


class RollNumberTests(TestCase):
    def test_parse(self):
        parsed = parse_roll_number('102303520')
        self.assertEqual(parsed.admission_year, 2023)
        self.assertEqual(parsed.programme_code, '03')
        self.assertEqual(parsed.serial, '520')

    def test_invalid_formats_rejected(self):
        for bad in ['', '12345', '1023035200', '202303520', '10230352A']:
            with self.assertRaises(ValidationError, msg=bad):
                validate_roll_number(bad)

    def test_year_and_semester(self):
        # Admitted July 2023
        self.assertEqual(year_and_semester(2023, date(2023, 9, 1)), (1, 1))
        self.assertEqual(year_and_semester(2023, date(2024, 2, 1)), (1, 2))
        self.assertEqual(year_and_semester(2023, date(2026, 2, 1)), (3, 6))  # report: 3rd yr, 6th sem
        self.assertEqual(year_and_semester(2023, date(2026, 8, 1)), (4, 7))
        self.assertEqual(year_and_semester(2019, date(2026, 8, 1)), (4, 7))  # clamped

    def test_branch_detected_and_overridable(self):
        BranchCode.objects.create(code='03', branch='Computer Science and Engineering')
        user = User.objects.create_user('102303520', password='x')
        student = Student.objects.create(roll_no='102303520', user=user, name='Keshav')
        self.assertEqual(student.branch, 'Computer Science and Engineering')
        self.assertEqual(student.admission_year, 2023)

        user2 = User.objects.create_user('102399001', password='x')
        unknown = Student.objects.create(roll_no='102399001', user=user2, name='X')
        self.assertEqual(unknown.branch, Student.UNASSIGNED)
        unknown.branch = 'Civil Engineering'  # admin override
        unknown.save()
        unknown.refresh_from_db()
        self.assertEqual(unknown.branch, 'Civil Engineering')


class AuthApiTests(TestCase):
    def setUp(self):
        BranchCode.objects.create(code='03', branch='Computer Science and Engineering')
        user = User.objects.create_user('102303520', password='Student@2026')
        Student.objects.create(roll_no='102303520', user=user, name='Keshav Sharma')
        self.client = APIClient()

    def test_login_returns_jwt_and_profile(self):
        res = self.client.post('/api/auth/login/', {'username': '102303520', 'password': 'Student@2026'},
                               format='json')
        self.assertEqual(res.status_code, 200)
        self.assertIn('access', res.data)
        self.assertIn('refresh', res.data)
        profile = res.data['user']['student']
        self.assertEqual(profile['branch'], 'Computer Science and Engineering')
        self.assertIn(profile['semester'], range(1, 9))

    def test_wrong_password(self):
        res = self.client.post('/api/auth/login/', {'username': '102303520', 'password': 'nope'},
                               format='json')
        self.assertEqual(res.status_code, 401)

    def test_endpoints_require_jwt(self):
        for url in ['/api/auth/me/', '/api/seat-map/', '/api/bookings/', '/api/books/mine/',
                    '/api/admin/dashboard/', '/api/notifications/']:
            self.assertEqual(self.client.get(url).status_code, 401, url)
        self.assertEqual(self.client.post('/api/gate/scan/', {'token': 'x'}).status_code, 401)

    def test_password_is_hashed(self):
        user = User.objects.get(username='102303520')
        self.assertNotIn('Student@2026', user.password)
        self.assertTrue(user.password.startswith(('pbkdf2_', 'argon2', 'bcrypt')))

    def test_change_password(self):
        login = self.client.post('/api/auth/login/', {'username': '102303520', 'password': 'Student@2026'},
                                 format='json')
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + login.data['access'])
        res = self.client.post('/api/auth/change-password/',
                               {'current_password': 'Student@2026', 'new_password': 'Library#Seat42'},
                               format='json')
        self.assertEqual(res.status_code, 204)
        self.assertTrue(User.objects.get(username='102303520').check_password('Library#Seat42'))
