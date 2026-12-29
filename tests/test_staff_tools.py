"""What staff do in the admin has to reach the students in the app."""
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.announcements.models import Announcement
from apps.authentication.models import User
from apps.courses.models import Course
from apps.notifications.models import Notification
from apps.support.models import SupportTicket
from tests.test_admin import PLAIN_STORAGES


def inline(prefix, *rows):
    data = {f'{prefix}-TOTAL_FORMS': len(rows), f'{prefix}-INITIAL_FORMS': 0}
    for i, row in enumerate(rows):
        data.update({f'{prefix}-{i}-{key}': value for key, value in row.items()})
    return data


@override_settings(SECURE_SSL_REDIRECT=False)
class StaffToolTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create(
            email='a@example.com', full_name='A', role='ADMIN', is_staff=True, is_superuser=True, is_verified=True)
        cls.student = User.objects.create(email='s@example.com', full_name='S', role='STUDENT', is_verified=True)

    def setUp(self):
        with_storage = self.settings(STORAGES=PLAIN_STORAGES)
        with_storage.enable()
        self.addCleanup(with_storage.disable)
        self.client.force_login(self.admin)

    def visible(self):
        self.client.logout()
        titles = [course['title'] for course in self.client.get('/api/courses/').data['results']]
        self.client.force_login(self.admin)
        return titles

    def add_course(self, **extra):
        return self.client.post(reverse('admin:courses_course_add'), {
            'title': 'New', 'description': 'd', 'instructor': self.admin.pk, 'price': '0', 'is_active': 'on',
            **inline('sections'), **extra,
        }, follow=True)

    def test_a_course_added_in_the_admin_reaches_explore(self):
        form = self.client.get(reverse('admin:courses_course_add')).context['adminform'].form
        self.assertTrue(form.initial['is_published'])
        self.add_course(is_published='on')
        self.assertEqual(self.visible(), ['New'])

    def test_an_unpublished_course_warns_and_can_be_published_from_the_list(self):
        page = self.add_course()
        self.assertContains(page, 'Students cannot see')
        self.assertEqual(self.visible(), [])
        self.client.post(reverse('admin:courses_course_changelist'), {
            'action': 'publish', '_selected_action': [Course.objects.get().pk]})
        self.assertEqual(self.visible(), ['New'])

    def test_an_announcement_is_sent_once_when_published(self):
        url = reverse('admin:announcements_announcement_add')
        data = {'title': 'Hello', 'content': 'c', 'author': self.admin.pk, 'target_audience': 'STUDENTS'}
        self.client.post(url, data)
        self.assertEqual(Notification.objects.count(), 0)
        change = reverse('admin:announcements_announcement_change', args=[Announcement.objects.get().pk])
        self.client.post(change, {**data, 'is_published': 'on'})
        self.client.post(change, {**data, 'is_published': 'on', 'content': 'edited'})
        self.assertEqual(list(Notification.objects.values_list('user', flat=True)), [self.student.pk])

    def test_a_reply_typed_in_the_admin_is_a_staff_reply(self):
        ticket = SupportTicket.objects.create(user=self.student, subject='Help', description='d')
        reply = self.client.post(reverse('admin:support_supportticket_change', args=[ticket.pk]), {
            'user': self.student.pk, 'subject': 'Help', 'description': 'd', 'status': 'open', 'priority': 'medium',
            **inline('replies', {'message': 'Try again now', 'ticket': ticket.pk}),
        })
        self.assertEqual(reply.status_code, 302)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'in_progress')
        self.assertTrue(ticket.replies.get().is_staff_reply)
        self.assertEqual(ticket.replies.get().sender, self.admin)
        self.assertEqual(Notification.objects.get().user, self.student)

    def test_600_level_is_accepted(self):
        self.client.force_authenticate(self.student)
        reply = self.client.put('/api/auth/profile/', {'level': '600'}, format='json')
        self.assertEqual((reply.status_code, reply.data['level']), (200, '600'))
