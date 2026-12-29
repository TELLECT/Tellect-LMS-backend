"""Accounts and courses for the app's phone tests. Local SQLite only.

Run: ./run_local.sh seed_phone_tests --media <folder with lesson.mp4 and notes.pdf>
Running it again resets the test accounts' passwords and progress.
"""
from datetime import time
from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.authentication.models import OTPVerification, User
from apps.cbt.models import CBTAttempt, CBTExam, Question
from apps.courses.models import Category, Course, CourseEnrollment, CourseSection, Lesson
from apps.dashboard.models import ReadingTimetable
from apps.pdfs.models import PDFMaterial, PDFReadProgress
from apps.videos.models import Video, VideoWatchProgress

PASSWORD = 'LocalTest123!'
ADMIN = 'admin@local.test'
TEACHER = 'teacher@local.test'
STUDENTS = {
    'student@local.test': 'Jeremaiah',      # the phone
    'spare@local.test': 'Spare Student',    # to be deleted
    'auto@local.test': 'Auto Student',      # automated tests
    'auto2@local.test': 'Auto Two',
}


class Command(BaseCommand):
    help = 'Seed the phone test accounts, courses, media and exams (local SQLite only)'

    def add_arguments(self, parser):
        parser.add_argument('--media', required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG or connection.vendor != 'sqlite' or settings.USE_S3:
            raise CommandError('Refusing: this only runs with DEBUG on, SQLite and local files.')
        media = Path(options['media'])

        teacher = self._user(TEACHER, 'Dr. Test Teacher', role='INSTRUCTOR')
        self._user(ADMIN, 'Local Admin', role='ADMIN', is_staff=True, is_superuser=True)
        students = [
            self._user(email, name, level='300', department='Computer Science', university='FUTA')
            for email, name in STUDENTS.items()
        ]
        for model in (CourseEnrollment, CBTAttempt, VideoWatchProgress, PDFReadProgress, ReadingTimetable):
            model.objects.filter(student__in=students).delete()
        OTPVerification.objects.filter(user__in=students).delete()

        science, _ = Category.objects.get_or_create(name='Computer Science')
        free = self._course(teacher, science, 'Data Structures and Algorithms', 0)
        paid = self._course(teacher, science, 'Introduction to Organic Chemistry', 5000)

        arrays = self._lesson(free, 'Basics', 0, 'Arrays', 0,
                              '<h2>Arrays</h2><p>An array keeps items side by side.</p>'
                              '<ul><li>Fast to read</li><li>Slow to grow</li></ul>')
        trees = self._lesson(free, 'Basics', 0, 'Trees', 1, '<p>A tree has a root and branches.</p>')
        self._lesson(free, 'Going further', 1, 'Graphs', 0, '<p>A graph links nodes with edges.</p>')
        self._lesson(paid, 'Start', 0, 'Carbon', 0, '<p>Paid text.</p>')

        if not Video.objects.filter(lesson=arrays).exists():
            for lesson, title in ((arrays, 'Arrays explained'), (trees, 'Trees explained')):
                with open(media / 'lesson.mp4', 'rb') as f:
                    Video.objects.create(
                        lesson=lesson, title=title, description='A short test video.',
                        status='approved', uploaded_by=teacher,
                        video_file=File(f, name='phone_test.mp4'),
                    )
            with open(media / 'notes.pdf', 'rb') as f:
                PDFMaterial.objects.create(
                    lesson=arrays, title='Array notes', uploaded_by=teacher,
                    pdf_file=File(f, name='phone_test.pdf'),
                )

        self._exam(free, 'Practice test', 10, 5)
        self._exam(free, 'Two-minute test', 2, 3)
        self._exam(free, 'One-minute test', 1, 3)

        for student in students:
            ReadingTimetable.objects.bulk_create(
                ReadingTimetable(student=student, day_of_week=day, subject=subject,
                                 start_time=start, end_time=end)
                for day in range(7)
                for subject, start, end in (
                    ('Data Structures', time(8), time(10)), ('Chemistry', time(14), time(16)),
                )
            )
        # auto2 starts enrolled, so the CBT tests do not depend on enrolling.
        CourseEnrollment.objects.create(student=User.objects.get(email='auto2@local.test'), course=free)
        self.stdout.write(self.style.SUCCESS(f'Ready. Password for every account: {PASSWORD}'))
        for email in (*STUDENTS, TEACHER, ADMIN):
            self.stdout.write(f'  {email}')

    def _user(self, email, name, **extra):
        user, _ = User.objects.update_or_create(
            email=email,
            defaults={'full_name': name, 'is_verified': True, 'is_active': True, **extra},
        )
        user.set_password(PASSWORD)
        user.save()
        return user

    def _course(self, teacher, category, title, price):
        course, _ = Course.objects.update_or_create(
            title=title,
            defaults={'instructor': teacher, 'category': category, 'price': price,
                      'is_published': True, 'description': f'{title}, for local testing.'},
        )
        return course

    def _lesson(self, course, section, section_order, title, order, content):
        section, _ = CourseSection.objects.get_or_create(
            course=course, title=section, defaults={'order': section_order})
        lesson, _ = Lesson.objects.update_or_create(
            section=section, title=title, defaults={'order': order, 'content': content})
        return lesson

    def _exam(self, course, title, minutes, questions):
        exam, created = CBTExam.objects.update_or_create(
            course=course, title=title,
            defaults={'duration_minutes': minutes, 'total_questions': questions, 'pass_score': 50})
        if created:
            # The right answer is always B, so a tester can choose the score.
            Question.objects.bulk_create(
                Question(exam=exam, order=n, text=f'Question {n}: what is {n} + {n}?',
                         option_a=str(2 * n + 1), option_b=str(2 * n), option_c=str(3 * n + 5),
                         option_d=str(n), correct_option='B')
                for n in range(1, questions + 1)
            )
