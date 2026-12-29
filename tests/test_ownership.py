import shutil
import tempfile
from pathlib import Path
from unittest import skipUnless

from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.announcements.models import Announcement
from apps.authentication.models import User
from apps.cbt.models import CBTExam
from apps.courses.management.commands.seed_samples import TEACHER, make_card, make_video
from apps.courses.models import Course, CourseEnrollment, CourseSection, Lesson
from apps.groups.models import GroupMembership, StudyGroup
from apps.pdfs.models import PDFMaterial
from apps.videos.models import Video

MEDIA = tempfile.mkdtemp()
has_ffmpeg = shutil.which('ffmpeg')


def tearDownModule():
    shutil.rmtree(MEDIA)


class Base(APITestCase):
    @classmethod
    def setUpTestData(cls):
        def user(name, role):
            return User.objects.create(email=f'{name}@example.com', phone_number='+2348012345678',
                                       full_name=name, role=role, is_verified=True)
        cls.admin, cls.owner, cls.other = user('a', 'ADMIN'), user('o', 'INSTRUCTOR'), user('x', 'INSTRUCTOR')
        cls.student = user('s', 'STUDENT')
        cls.course = Course.objects.create(title='Mine', description='d', instructor=cls.owner, is_published=True)
        cls.section = CourseSection.objects.create(course=cls.course, title='S')
        cls.lesson = Lesson.objects.create(section=cls.section, title='L')
        cls.exam = CBTExam.objects.create(course=cls.course, title='E')

    def as_(self, user):
        self.client.force_authenticate(user)
        return self.client


@override_settings(MEDIA_ROOT=MEDIA)
class OwnershipTests(Base):
    def _attempts(self):
        question = {'text': 'Q', 'option_a': '1', 'option_b': '2', 'option_c': '3', 'option_d': '4', 'correct_option': 'C'}
        pdf = SimpleUploadedFile('n.pdf', b'%PDF-1.4', content_type='application/pdf')
        c, s, l = self.course.id, self.section.id, self.lesson.id
        return [
            ('patch', f'/api/courses/{c}/', {'title': 'New'}, 200),
            ('post', '/api/courses/sections/', {'course': c, 'title': 'New'}, 201),
            ('patch', f'/api/courses/sections/{s}/', {'title': 'New'}, 200),
            ('post', '/api/courses/lessons/', {'section': s, 'title': 'New'}, 201),
            ('patch', f'/api/courses/lessons/{l}/', {'title': 'New'}, 200),
            ('post', '/api/cbt/manage/create/', {'course': c, 'title': 'New'}, 201),
            ('post', f'/api/cbt/manage/{self.exam.id}/questions/', question, 201),
            ('post', '/api/pdfs/upload/', {'lesson': l, 'title': 'New', 'pdf_file': pdf}, 201),
            ('delete', f'/api/courses/lessons/{l}/', {}, 204),
            ('delete', f'/api/courses/sections/{s}/', {}, 204),
            ('delete', f'/api/courses/{c}/', {}, 204),
        ]

    def _run(self, user, allowed):
        self.as_(user)
        for method, url, data, ok in self._attempts():
            with self.subTest(user=user.full_name, method=method, url=url):
                kwargs = {'format': 'multipart' if 'pdfs' in url else 'json'}
                self.assertEqual(getattr(self.client, method)(url, data, **kwargs).status_code, ok if allowed else 403)

    def test_other_instructor_cannot_change_anything(self):
        self._run(self.other, False)
        self.course.refresh_from_db()
        self.assertEqual(self.course.title, 'Mine')

    def test_owner_can(self):
        self._run(self.owner, True)

    def test_admin_can(self):
        self._run(self.admin, True)

    def test_section_cannot_be_moved_into_someone_elses_course(self):
        theirs = Course.objects.create(title='Theirs', description='d', instructor=self.other)
        reply = self.as_(self.owner).patch(f'/api/courses/sections/{self.section.id}/', {'course': theirs.id}, format='json')
        self.assertEqual(reply.status_code, 403)

    def test_only_admins_review_videos(self):
        video = Video.objects.create(lesson=self.lesson, title='V', video_file='videos/v.mp4', uploaded_by=self.owner)
        for action in ('approve', 'reject'):
            self.assertEqual(self.as_(self.owner).post(f'/api/videos/{video.id}/{action}/').status_code, 403)
            self.assertEqual(self.as_(self.admin).post(f'/api/videos/{video.id}/{action}/').status_code, 200)


class PrivacyTests(Base):
    def test_other_peoples_contact_details_are_not_sent(self):
        CourseEnrollment.objects.create(student=self.student, course=self.course)
        group = StudyGroup.objects.create(name='G', created_by=self.owner)
        for member in (self.owner, self.student):
            GroupMembership.objects.create(group=group, student=member)
        Announcement.objects.create(title='T', content='C', author=self.admin)
        self.as_(self.student)
        for url in ('/api/courses/', f'/api/courses/{self.course.id}/', '/api/courses/my-courses/', '/api/dashboard/',
                    '/api/groups/', f'/api/groups/{group.id}/', f'/api/groups/{group.id}/members-progress/',
                    '/api/announcements/list/'):
            with self.subTest(url):
                reply = self.client.get(url)
                self.assertEqual(reply.status_code, 200)
                self.assertNotContains(reply, '@example.com')
                self.assertNotContains(reply, '+234801')
        self.assertContains(self.client.get('/api/auth/profile/'), 's@example.com')


@skipUnless(has_ffmpeg, 'needs ffmpeg')
@override_settings(MEDIA_ROOT=MEDIA)
class MediaTests(Base):
    def test_uploaded_video_completes_its_lesson(self):
        folder = Path(tempfile.mkdtemp(dir=MEDIA))
        make_card(folder / 'c.png', 'T', '#000000')
        make_video(folder / 'v.mp4', folder / 'c.png', 10)
        upload = SimpleUploadedFile('v.mp4', (folder / 'v.mp4').read_bytes(), content_type='video/mp4')
        reply = self.as_(self.owner).post('/api/videos/upload/', {'lesson': self.lesson.id, 'title': 'V', 'video_file': upload})
        self.assertEqual((reply.status_code, reply.data['duration_seconds']), (201, 10))
        with default_storage.open(Video.objects.get().video_file.name) as saved:
            self.assertEqual(saved.read(), (folder / 'v.mp4').read_bytes())
        pk = reply.data['id']
        self.as_(self.admin).post(f'/api/videos/{pk}/approve/')
        CourseEnrollment.objects.create(student=self.student, course=self.course)
        self.as_(self.student).post(f'/api/videos/{pk}/update-progress/', {'watched_seconds': 10}, format='json')
        self.assertTrue(CourseEnrollment.objects.get().is_completed)

        Video.objects.update(duration_seconds=0)
        call_command('fill_video_durations', verbosity=0)
        self.assertEqual(Video.objects.get().duration_seconds, 10)

    def test_unreadable_video_still_uploads(self):
        upload = SimpleUploadedFile('v.mp4', b'not a video', content_type='video/mp4')
        reply = self.as_(self.owner).post('/api/videos/upload/', {'lesson': self.lesson.id, 'title': 'V', 'video_file': upload})
        self.assertEqual((reply.status_code, reply.data['duration_seconds']), (201, 0))

    def test_samples_can_be_added_twice_and_removed(self):
        call_command('seed_samples')
        call_command('seed_samples')
        videos = Video.objects.filter(uploaded_by__email=TEACHER)
        self.assertEqual((videos.count(), PDFMaterial.objects.count()), (5, 6))
        self.assertEqual(sorted(v.duration_seconds for v in videos), [15, 20, 20, 25, 30])
        self.assertFalse(User.objects.get(email=TEACHER).has_usable_password())
        name = videos[0].video_file.name
        self.assertTrue(default_storage.exists(name))
        call_command('seed_samples', remove=True)
        self.assertFalse(default_storage.exists(name))
        self.assertEqual(list(Course.objects.all()), [self.course])
        self.assertEqual(User.objects.count(), 4)
