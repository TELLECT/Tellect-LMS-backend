from rest_framework.test import APITestCase

from apps.authentication.models import User
from apps.courses.models import Course, CourseSection, Lesson
from apps.videos.models import Video


class CourseContentTests(APITestCase):
    def setUp(self):
        self.teacher = User.objects.create_user(
            email='t@example.com', password='x', full_name='T', role='INSTRUCTOR', is_verified=True)
        self.student = User.objects.create_user(
            email='s@example.com', password='x', full_name='S', is_verified=True)
        self.course = Course.objects.create(
            title='Free', description='', instructor=self.teacher, is_published=True)
        section = CourseSection.objects.create(course=self.course, title='One')
        self.lessons = [Lesson.objects.create(section=section, title=f'L{i}', order=i) for i in range(2)]
        self.client.force_authenticate(self.student)

    def _enrollment(self):
        return self.client.get(f'/api/courses/{self.course.id}/').data['enrollment']

    def test_detail_carries_only_the_callers_progress(self):
        self.assertIsNone(self._enrollment())
        self.assertEqual(self.client.post(f'/api/courses/{self.course.id}/enroll/').status_code, 201)
        self.assertEqual(self._enrollment(), {
            'progress_percentage': 0, 'is_completed': False, 'completed_lessons': []})
        self.client.post(f'/api/courses/lessons/{self.lessons[0].id}/complete/')
        self.assertEqual(self._enrollment(), {
            'progress_percentage': 50, 'is_completed': False, 'completed_lessons': [self.lessons[0].id]})

        self.client.force_authenticate(self.teacher)
        self.assertIsNone(self._enrollment())
        self.client.force_authenticate(None)
        self.assertIsNone(self._enrollment())

    def test_paid_course_cannot_be_enrolled_for_free(self):
        Course.objects.filter(pk=self.course.pk).update(price=5000)
        self.assertEqual(self.client.post(f'/api/courses/{self.course.id}/enroll/').status_code, 402)
        self.assertIsNone(self._enrollment())

    def test_watching_again_keeps_a_video_completed(self):
        video = Video.objects.create(
            lesson=self.lessons[0], title='V', video_file='videos/v.mp4', duration_seconds=100,
            status='approved', uploaded_by=self.teacher)
        self.client.post(f'/api/courses/{self.course.id}/enroll/')
        url = f'/api/videos/{video.id}/update-progress/'
        for seconds, done in ((50, False), (95, True), (5, True)):
            reply = self.client.post(url, {'watched_seconds': seconds}, format='json').data
            self.assertEqual((reply['watched_seconds'], reply['is_completed']), (seconds, done))
        self.assertEqual(self._enrollment()['completed_lessons'], [self.lessons[0].id])
