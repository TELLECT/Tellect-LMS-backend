import json
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.announcements.models import Announcement
from apps.authentication.models import User
from apps.cbt.models import CBTExam
from apps.courses.models import Course, CourseEnrollment, CourseSection, Lesson
from apps.groups.models import GroupMembership, StudyGroup
from apps.notifications.models import Notification
from apps.payments.models import Transaction
from apps.pdfs.models import PDFMaterial
from apps.support.models import SupportTicket


class RegressionTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        def user(name, role):
            return User.objects.create(email=f'{name}@example.com', full_name=name, role=role, is_verified=True)
        cls.admin, cls.teacher, cls.student = user('a', 'ADMIN'), user('t', 'INSTRUCTOR'), user('s', 'STUDENT')
        cls.course = Course.objects.create(
            title='Paid', description='', instructor=cls.teacher, is_published=True, price=5000)
        section = CourseSection.objects.create(course=cls.course, title='S')
        cls.lesson = Lesson.objects.create(section=section, title='L', content='secret')

    def as_(self, user):
        self.client.force_authenticate(user)
        return self.client

    def post(self, url, data):
        return self.client.post(url, data, format='json')

    def test_home_pages(self):
        self.assertEqual(self.as_(self.student).get('/api/').status_code, 200)
        self.assertTrue(self.client.get('/').data['quick_links']['health_check'].endswith('testserver/health/'))

    def test_paid_lesson_text_needs_enrollment(self):
        def texts():
            detail = self.client.get(f'/api/courses/{self.course.id}/').data
            found = {detail['sections'][0]['lessons'][0]['content']}
            if self.client.handler._force_user:
                found.add(self.client.get(f'/api/courses/lessons/{self.lesson.id}/').data['content'])
                found.add(self.client.get('/api/courses/sections/').data['results'][0]['lessons'][0]['content'])
            return found
        self.assertEqual(texts(), {''})
        self.as_(self.student)
        self.assertEqual(texts(), {''})
        CourseEnrollment.objects.create(student=self.student, course=self.course)
        self.assertEqual(texts(), {'secret'})
        self.as_(self.teacher)
        self.assertEqual(texts(), {'secret'})

    def test_unpublished_course_is_hidden_except_from_its_students(self):
        Course.objects.filter(pk=self.course.pk).update(is_published=False, price=0)
        url = f'/api/courses/{self.course.id}/'
        self.assertEqual(self.client.get(url).status_code, 404)
        self.as_(self.student)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url + 'enroll/').status_code, 404)
        CourseEnrollment.objects.create(student=self.student, course=self.course)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.as_(self.teacher).get(url).status_code, 200)

    def test_pdf_list_hides_locked_file_and_completion_sticks(self):
        pdf = PDFMaterial.objects.create(
            lesson=self.lesson, title='P', pdf_file='pdfs/p.pdf', uploaded_by=self.teacher, is_downloadable=False)
        CourseEnrollment.objects.create(student=self.student, course=self.course)
        url = f'/api/pdfs/course/{self.course.id}/'
        self.assertNotIn('pdf_file', self.as_(self.student).get(url).data['results'][0])
        for pages, done in ((3, False), (10, True), (1, True)):
            reply = self.post(f'/api/pdfs/{pdf.id}/update-progress/', {'pages_read': pages, 'total_pages': 10})
            self.assertEqual(reply.data['is_completed'], done)
        self.assertIn('pdf_file', self.as_(self.teacher).get(url).data['results'][0])

    def test_bad_ids_are_rejected_not_crashes(self):
        group = StudyGroup.objects.create(name='G', created_by=self.student)
        GroupMembership.objects.create(group=group, student=self.student, role='admin')
        self.as_(self.student)
        self.assertEqual(self.post(f'/api/groups/{group.id}/remove-member/', {'user_id': 'x'}).status_code, 400)
        self.assertEqual(self.post('/api/certificates/generate/', {'course_id': 'x'}).status_code, 400)

    def test_add_question_validates(self):
        exam = CBTExam.objects.create(course=self.course, title='E')
        url = f'/api/cbt/manage/{exam.id}/questions/'
        good = {'text': 'Q', 'option_a': '1', 'option_b': '2', 'option_c': '3', 'option_d': '4', 'correct_option': 'C'}
        self.as_(self.teacher)
        self.assertEqual(self.post(url, {**good, 'order': 'x'}).status_code, 400)
        self.assertEqual(self.post(url, {**good, 'correct_option': 'E'}).status_code, 400)
        self.assertEqual(self.post(url, good).status_code, 201)
        exam.refresh_from_db()
        self.assertEqual((exam.total_questions, exam.questions.get().correct_option), (1, 'C'))

    def test_ticket_status_is_validated(self):
        ticket = SupportTicket.objects.create(user=self.student, subject='S', description='D')
        url = f'/api/support/tickets/{ticket.id}/'
        self.as_(self.admin)
        self.assertEqual(self.client.patch(url, {'status': 'nonsense'}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(url, {'status': 'closed'}, format='json').data['status'], 'closed')

    def test_announcement_visibility_and_draft_notifications(self):
        def make(**extra):
            return Announcement.objects.create(title='T', content='C', author=self.admin, **extra)
        hidden = [make(is_published=False), make(target_audience='INSTRUCTORS'),
                  make(expires_at=timezone.now() - timedelta(days=1))]
        shown = make()
        self.as_(self.student)
        for item in hidden:
            self.assertEqual(self.client.get(f'/api/announcements/{item.id}/').status_code, 404)
        self.assertEqual(self.client.get(f'/api/announcements/{shown.id}/').status_code, 200)
        self.assertEqual(self.as_(self.teacher).get(f'/api/announcements/{hidden[0].id}/').status_code, 200)

        draft = {'title': 'D', 'content': 'C', 'is_published': False}
        self.assertEqual(self.post('/api/announcements/create/', draft).status_code, 201)
        self.assertEqual(Notification.objects.count(), 0)
        self.post('/api/announcements/create/', {'title': 'x' * 255, 'content': 'C'})
        self.assertEqual(Notification.objects.count(), 3)
        self.assertEqual(len(Notification.objects.first().title), 255)

    def test_demoted_admin_loses_admin_site(self):
        other = User.objects.create(email='o@example.com', full_name='O', role='ADMIN', is_staff=True)
        self.as_(self.admin)
        self.post(f'/api/auth/{other.id}/promote/', {'role': 'STUDENT'})
        other.refresh_from_db()
        self.assertEqual((other.role, other.is_staff), ('STUDENT', False))

    def test_login_with_capitals_in_stored_email_and_superuser_role(self):
        user = User.objects.create_superuser('Boss@example.com', 'pw-for-test', full_name='B')
        self.assertEqual(user.role, 'ADMIN')
        reply = self.post('/api/auth/login/', {'email': 'boss@example.com', 'password': 'pw-for-test'})
        self.assertEqual(reply.status_code, 200)

    @override_settings(PAYSTACK_MOCK_MODE=True)
    def test_repeated_webhook_does_not_undo_refund(self):
        txn = Transaction.objects.create(
            user=self.student, course=self.course, amount=5000, reference='R', status='REFUNDED')
        reply = self.client.post(
            '/api/payments/webhook/paystack/',
            json.dumps({'event': 'charge.success', 'data': {'reference': 'R', 'amount': 500000}}),
            content_type='application/json', HTTP_X_PAYSTACK_SIGNATURE='test-signature')
        self.assertEqual(reply.status_code, 200)
        txn.refresh_from_db()
        self.assertEqual(txn.status, 'REFUNDED')
        self.assertFalse(CourseEnrollment.objects.exists())
