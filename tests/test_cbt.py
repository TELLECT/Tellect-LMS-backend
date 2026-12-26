from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.authentication.models import User
from apps.cbt.models import CBTAttempt, CBTExam, Question
from apps.courses.models import Course, CourseEnrollment
from apps.notifications.models import Notification


class CbtTestCase(TestCase):
    def setUp(self):
        self.student = self._user('student@example.com')
        teacher = self._user('teacher@example.com', role='INSTRUCTOR')
        self.course = Course.objects.create(title='Algebra', description='x', instructor=teacher)
        CourseEnrollment.objects.create(student=self.student, course=self.course)
        self.exam = CBTExam.objects.create(course=self.course, title='Mock', duration_minutes=30)
        self.questions = [
            Question.objects.create(
                exam=self.exam, text=f'Q{n}', option_a='1', option_b='2', option_c='3',
                option_d='4', correct_option='B', order=n,
            )
            for n in (1, 2)
        ]
        self.client = self._client(self.student)

    def _user(self, email, role='STUDENT'):
        return User.objects.create(email=email, full_name=email, role=role, is_verified=True)

    def _client(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def _start(self):
        response = self.client.post(f'/api/cbt/{self.exam.id}/start/')
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def _post(self, attempt_id, action, data=None, client=None):
        return (client or self.client).post(f'/api/cbt/attempt/{attempt_id}/{action}/', data or {}, format='json')

    def _answer(self, attempt_id, option, question=0):
        return self._post(attempt_id, 'answer', {
            'question_id': self.questions[question].id, 'selected_option': option,
        })

    def _expire(self, attempt_id, minutes=32):
        CBTAttempt.objects.filter(pk=attempt_id).update(started_at=timezone.now() - timedelta(minutes=minutes))

    def test_submit_scores_and_reveals_answers(self):
        attempt = self._start()['id']
        self.assertEqual(self._answer(attempt, 'B').status_code, 200)
        self.assertEqual(self._answer(attempt, 'A', question=1).status_code, 200)
        data = self._post(attempt, 'submit').data
        self.assertEqual((data['score'], data['correct_answers'], data['total_questions']), (50, 1, 2))
        self.assertTrue(data['passed'])
        self.assertEqual([a['is_correct'] for a in data['attempt']['answers']], [True, False])
        self.assertEqual([a['correct_option'] for a in data['attempt']['answers']], ['B', 'B'])

    def test_nothing_reveals_answers_during_the_test(self):
        start = self._start()
        self._answer(start['id'], 'B')
        detail = self.client.get(f'/api/cbt/attempt/{start["id"]}/').data
        resumed = self.client.post(f'/api/cbt/{self.exam.id}/start/').data
        for payload in (start, detail, resumed):
            for answer in payload['answers']:
                self.assertIsNone(answer['is_correct'])
                self.assertIsNone(answer['correct_option'])
                self.assertNotIn('correct_option', answer['question'])
        for question in start['questions']:
            self.assertNotIn('correct_option', question)

    def test_second_submit_is_rejected_and_changes_nothing(self):
        attempt = self._start()['id']
        self._answer(attempt, 'B')
        self._post(attempt, 'submit')
        for action in ('submit', 'auto-submit'):
            self.assertEqual(self._post(attempt, action).status_code, 409)
        self.assertEqual(self._answer(attempt, 'B', question=1).status_code, 409)
        saved = CBTAttempt.objects.get(pk=attempt)
        self.assertEqual((saved.status, saved.score), ('submitted', 50))
        self.assertEqual(Notification.objects.filter(user=self.student).count(), 1)

    def test_late_answer_is_rejected_but_earlier_ones_count(self):
        attempt = self._start()['id']
        self._answer(attempt, 'B')
        self._expire(attempt)
        self.assertEqual(self._answer(attempt, 'B', question=1).status_code, 409)
        saved = CBTAttempt.objects.get(pk=attempt)
        self.assertEqual((saved.status, saved.score), ('timed_out', 50))

    def test_late_submit_is_recorded_as_timed_out(self):
        attempt = self._start()['id']
        self._answer(attempt, 'B')
        self._expire(attempt, minutes=60 * 24)
        response = self._post(attempt, 'submit')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['attempt']['status'], 'timed_out')
        self.assertEqual(response.data['score'], 50)
        # Ended at its deadline, not a day later.
        self.assertEqual(response.data['attempt']['time_taken_seconds'], 31 * 60)

    def test_submit_within_grace_is_accepted(self):
        attempt = self._start()['id']
        CBTAttempt.objects.filter(pk=attempt).update(started_at=timezone.now() - timedelta(minutes=30, seconds=30))
        self.assertEqual(self._post(attempt, 'submit').data['attempt']['status'], 'submitted')

    def test_starting_again_resumes_with_time_left(self):
        first = self._start()
        self.assertAlmostEqual(first['seconds_left'], 1800, delta=5)
        self._expire(first['id'], minutes=10)
        again = self.client.post(f'/api/cbt/{self.exam.id}/start/')
        self.assertEqual((again.status_code, again.data['id']), (200, first['id']))
        self.assertAlmostEqual(again.data['seconds_left'], 1200, delta=5)

    def test_starting_after_an_expired_attempt_reports_it(self):
        first = self._start()['id']
        self._expire(first)
        response = self.client.post(f'/api/cbt/{self.exam.id}/start/')
        self.assertEqual(response.data['attempt']['status'], 'timed_out')
        self.assertNotIn('questions', response.data)
        self.assertNotEqual(self._start()['id'], first)

    def test_attempt_limit_and_best_score(self):
        detail = self.client.get(f'/api/cbt/{self.exam.id}/').data
        self.assertEqual((detail['attempts_left'], detail['best_score']), (5, None))
        self.assertEqual(detail['total_questions'], 2)
        for n in range(5):
            attempt = self._start()['id']
            if n == 1:
                self._answer(attempt, 'B')
            self._post(attempt, 'submit')
        detail = self.client.get(f'/api/cbt/{self.exam.id}/').data
        self.assertEqual((detail['attempts_used'], detail['attempts_left'], detail['best_score']), (5, 0, 50))
        self.assertEqual(self.client.post(f'/api/cbt/{self.exam.id}/start/').status_code, 403)

    def test_detail_reports_an_attempt_in_progress(self):
        attempt = self._start()['id']
        url = f'/api/cbt/{self.exam.id}/'
        self.assertTrue(self.client.get(url).data['has_active_attempt'])
        self._expire(attempt)
        detail = self.client.get(url).data
        self.assertEqual((detail['has_active_attempt'], detail['attempts_used']), (False, 1))

    def test_other_students_attempt_is_not_found(self):
        attempt = self._start()['id']
        other = self._client(self._user('other@example.com'))
        self.assertEqual(self._post(attempt, 'submit', client=other).status_code, 404)
        self.assertEqual(other.get(f'/api/cbt/attempt/{attempt}/').status_code, 404)

    def test_exams_need_enrolment(self):
        other = self._client(self._user('other@example.com'))
        self.assertEqual(other.get(f'/api/cbt/course/{self.course.id}/').status_code, 403)
        self.assertEqual(other.post(f'/api/cbt/{self.exam.id}/start/').status_code, 403)

    def test_bad_input_is_an_error_not_a_crash(self):
        attempt = self._start()['id']
        for question_id in ('abc', None, 999999, [1]):
            response = self._post(attempt, 'answer', {'question_id': question_id, 'selected_option': 'A'})
            self.assertEqual(response.status_code, 404)
        self.assertEqual(self._answer(attempt, 'E').status_code, 400)

    def test_exam_without_questions_cannot_start(self):
        empty = CBTExam.objects.create(course=self.course, title='Empty')
        self.assertEqual(self.client.post(f'/api/cbt/{empty.id}/start/').status_code, 400)
        self.assertFalse(CBTAttempt.objects.filter(exam=empty).exists())

    def test_overview_averages_every_finished_test(self):
        first = self._start()['id']
        self._answer(first, 'B')
        self._post(first, 'submit')
        second = self._start()['id']
        self._expire(second)
        self._post(second, 'submit')
        self._start()  # still running: must not count
        cbt = self.client.get('/api/analytics/overview/').data['cbt']
        self.assertEqual((cbt['total_attempts'], cbt['average_score']), (2, 25.0))
