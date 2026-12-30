from unittest.mock import patch

import requests

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.announcements.models import Announcement
from apps.authentication.models import OTPVerification, User
from apps.courses.models import Category, Course, CourseEnrollment
from apps.support.models import SupportTicket, TicketReply
from tellect.throttling import ScopedThrottle

NEW = {'full_name': 'Jeremaiah', 'email': 'j@example.com', 'password': 'Str0ng!Pass9', 'confirm_password': 'Str0ng!Pass9'}


class Base(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def user(self, name, role='STUDENT'):
        return User.objects.create(email=f'{name}@example.com', full_name=name, role=role, is_verified=True)


class LimitTests(Base):
    def setUp(self):
        super().setUp()
        rates = patch.dict(ScopedThrottle.THROTTLE_RATES, login='10/minute')
        rates.start()
        self.addCleanup(rates.stop)

    def _login(self, email, **headers):
        return self.client.post('/api/auth/login/', {'email': email, 'password': 'x'}, format='json', **headers).status_code

    def test_a_faked_address_does_not_reset_the_limit(self):
        codes = [self._login(f'{n}@example.com', HTTP_X_FORWARDED_FOR=f'1.1.1.{n}') for n in range(11)]
        self.assertEqual(codes, [401] * 10 + [429])

    @override_settings(CLIENT_IP_HEADER='HTTP_CF_CONNECTING_IP')
    def test_students_behind_the_host_are_counted_apart(self):
        first = [self._login(f'{n}@example.com', HTTP_CF_CONNECTING_IP='1.1.1.1') for n in range(11)]
        self.assertEqual(first[-1], 429)
        self.assertEqual(self._login('z@example.com', HTTP_CF_CONNECTING_IP='2.2.2.2'), 401)

    @override_settings(CLIENT_IP_HEADER='HTTP_CF_CONNECTING_IP')
    def test_one_account_is_protected_from_many_addresses(self):
        codes = [self._login('A@example.com ' if n % 2 else 'a@example.com', HTTP_CF_CONNECTING_IP=f'1.1.2.{n}')
                 for n in range(31)]
        self.assertEqual(codes, [401] * 30 + [429])

    def test_a_body_that_is_not_an_object_is_refused(self):
        self.assertEqual(self.client.post('/api/auth/login/', [1], format='json').status_code, 400)


class EmailTests(Base):
    broken = patch('apps.authentication.utils.send_mail', side_effect=OSError('no route'))

    def test_failed_sign_up_email_is_reported_and_can_be_retried(self):
        with self.broken, self.assertLogs('apps.authentication.utils', 'ERROR'):
            reply = self.client.post('/api/auth/register/', NEW, format='json')
        self.assertEqual(reply.status_code, 503)
        self.assertIn('could not send', reply.data['detail'])
        self.assertFalse(User.objects.exists())
        self.assertEqual(self.client.post('/api/auth/register/', NEW, format='json').status_code, 201)

    def test_failed_reset_email_leaves_no_code_to_wait_for(self):
        self.user('r')
        with self.broken, self.assertLogs('apps.authentication.utils', 'ERROR'):
            reply = self.client.post('/api/auth/password/reset/', {'email': 'r@example.com'}, format='json')
        self.assertEqual(reply.status_code, 503)
        self.assertFalse(OTPVerification.objects.exists())


@override_settings(SHOW_CODES_IN_APP=True)
class ShownCodeTests(Base):
    reset = '/api/auth/password/reset/'

    def test_students_get_their_code_without_any_email(self):
        with EmailTests.broken as send:
            reply = self.client.post('/api/auth/register/', NEW, format='json')
            self.assertEqual(reply.status_code, 201)
            done = self.client.post('/api/auth/verify-otp/', {'email': NEW['email'], 'code': reply.data['otp']}, format='json')
            self.assertEqual(done.status_code, 200)
            self.user('s')
            self.assertIn('otp', self.client.post(self.reset, {'email': 's@example.com'}, format='json').data)
        send.assert_not_called()

    def test_staff_codes_are_never_shown(self):
        self.user('t', 'INSTRUCTOR'), self.user('a', 'ADMIN')
        User.objects.filter(pk=self.user('p').pk).update(is_staff=True)
        User.objects.filter(pk=self.user('q').pk).update(is_superuser=True)
        for name in 'tapq':
            reply = self.client.post(self.reset, {'email': f'{name}@example.com'}, format='json')
            self.assertEqual((reply.status_code, 'otp' in reply.data), (200, False))

    @override_settings(SHOW_CODES_IN_APP=False)
    def test_off_means_off(self):
        self.assertNotIn('otp', self.client.post('/api/auth/register/', NEW, format='json').data)


class PermissionTests(Base):
    def test_a_course_with_students_cannot_be_deleted(self):
        teacher = self.user('t', 'INSTRUCTOR')
        course = Course.objects.create(title='C', description='d', instructor=teacher)
        CourseEnrollment.objects.create(student=self.user('s'), course=course)
        for user in (teacher, self.user('a', 'ADMIN')):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.delete(f'/api/courses/{course.id}/').status_code, 409)
        self.assertEqual(CourseEnrollment.objects.count(), 1)

    def test_instructors_change_only_their_own_announcements(self):
        owner, admin = self.user('o', 'INSTRUCTOR'), self.user('a', 'ADMIN')
        url = f"/api/announcements/{Announcement.objects.create(title='T', content='C', author=owner).pk}/"
        self.client.force_authenticate(self.user('x', 'INSTRUCTOR'))
        self.assertEqual(self.client.put(url, {'title': 'N'}, format='json').status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.client.force_authenticate(owner)
        self.assertEqual(self.client.put(url, {'title': 'N'}, format='json').status_code, 200)
        self.client.force_authenticate(admin)
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_totals_are_for_admins_and_health_gives_nothing_away(self):
        self.assertEqual(self.client.get('/api/metrics/').status_code, 401)
        self.client.force_authenticate(self.user('s'))
        self.assertEqual(self.client.get('/api/metrics/').status_code, 403)
        self.client.force_authenticate(self.user('a', 'ADMIN'))
        self.assertEqual(self.client.get('/api/metrics/').status_code, 200)
        health = self.client.get('/health/')
        self.assertEqual(health.data['services']['database'], {'status': 'healthy'})
        self.assertNotContains(health, 'version')


class QueryCountTests(Base):
    """The number of queries must not grow with the number of rows."""
    def setUp(self):
        super().setUp()
        self.student = self.user('s')
        self.client.force_authenticate(self.student)

    def _add(self, count):
        for n in range(count):
            teacher = self.user(f't{User.objects.count()}', 'INSTRUCTOR')
            course = Course.objects.create(title='C', description='d', instructor=teacher, is_published=True,
                                           category=Category.objects.create(name=f'k{User.objects.count()}'))
            CourseEnrollment.objects.create(student=self.student, course=course)
            ticket = SupportTicket.objects.create(user=self.student, subject='S', description='D')
            TicketReply.objects.create(ticket=ticket, sender=teacher, message='M')
            Announcement.objects.create(title='T', content='C', author=teacher)

    def test_lists_do_not_slow_down(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def counts():
            found = {}
            for url in ('/api/courses/', '/api/courses/my-courses/', '/api/dashboard/', '/api/support/tickets/',
                        '/api/announcements/list/'):
                with CaptureQueriesContext(connection) as queries:
                    self.assertEqual(self.client.get(url).status_code, 200)
                found[url] = len(queries)
            return found
        self._add(2)
        few = counts()
        self._add(6)
        self.assertEqual(counts(), few)


class BrevoTests(Base):
    @override_settings(EMAIL_BACKEND='apps.authentication.brevo.EmailBackend', BREVO_API_KEY='k',
                       DEFAULT_FROM_EMAIL='Tellect Campus <hello@example.com>')
    def test_codes_go_through_brevo_and_failures_show(self):
        with patch('apps.authentication.brevo.requests.post') as post:
            self.assertEqual(self.client.post('/api/auth/register/', NEW, format='json').status_code, 201)
        sent = post.call_args.kwargs
        self.assertEqual(sent['headers'], {'api-key': 'k'})
        self.assertEqual(sent['json']['sender'], {'name': 'Tellect Campus', 'email': 'hello@example.com'})
        self.assertEqual(sent['json']['to'], [{'email': NEW['email']}])
        self.assertIn(OTPVerification.objects.get().code, sent['json']['textContent'])
        refused = requests.Response()
        refused.status_code = 401
        with patch('apps.authentication.brevo.requests.post', return_value=refused), \
                self.assertLogs('apps.authentication.utils', 'ERROR'):
            reply = self.client.post('/api/auth/register/', {**NEW, 'email': 'k@example.com'}, format='json')
        self.assertEqual(reply.status_code, 503)


class DeleteAccountTests(Base):
    def test_personal_details_are_erased_and_records_kept(self):
        self.client.post('/api/auth/register/', NEW, format='json')
        User.objects.update(is_verified=True, phone_number='+2348012345678', university='FUTA')
        login = {'email': NEW['email'], 'password': NEW['password']}
        tokens = self.client.post('/api/auth/login/', login, format='json').data
        user = User.objects.get()
        course = Course.objects.create(title='C', description='d', instructor=self.user('t', 'INSTRUCTOR'))
        CourseEnrollment.objects.create(student=user, course=course)
        SupportTicket.objects.create(user=user, subject='S', description='My number is 080')
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        self.assertEqual(self.client.delete('/api/auth/delete/').status_code, 200)

        user.refresh_from_db()
        self.assertEqual((user.full_name, user.phone_number, user.university, user.is_active),
                         ('Deleted student', '', '', False))
        self.assertNotIn('j@example', user.email)
        self.assertFalse(SupportTicket.objects.exists())
        self.assertTrue(CourseEnrollment.objects.filter(student=user).exists())
        self.assertEqual(self.client.get('/api/auth/profile/').status_code, 401)
        self.client.credentials()
        self.assertEqual(self.client.post('/api/auth/token/refresh/', {'refresh': tokens['refresh']}, format='json').status_code, 401)
        self.assertEqual(self.client.post('/api/auth/login/', login, format='json').status_code, 401)
        # The address is free again.
        self.assertEqual(self.client.post('/api/auth/register/', NEW, format='json').status_code, 201)
