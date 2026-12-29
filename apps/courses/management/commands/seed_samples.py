"""Sample courses with real, playable videos and PDFs, to try the app with.

    python manage.py seed_samples            add them (safe to run again)
    python manage.py seed_samples --remove   take them all out again

Everything belongs to one "Sample Teacher" account that nobody can log in to,
which is also how --remove finds it. No existing data is touched. Needs ffmpeg.
"""
import subprocess
import tempfile
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from apps.authentication.models import User
from apps.cbt.models import CBTExam, Question
from apps.courses.models import Category, Course, CourseSection, Lesson
from apps.pdfs.models import PDFMaterial
from apps.videos.models import Video

TEACHER = 'sample-teacher@tellect.invalid'

# title, category, price, colour, sections -> lessons (title, text, video seconds, pdf pages, downloadable)
COURSES = [
    ('Sample: Data Structures', 'Computer Science', 0, '#1f4e79', [
        ('Basics', [
            ('Arrays', 'An array keeps items side by side, so reading any of them is fast.', 20, 3, True),
            ('Linked lists', 'Each item points to the next one, so adding is cheap.', 30, 2, True)]),
        ('Going further', [
            ('Trees', 'A tree has one root, and every other node has one parent.', 15, 4, False)]),
    ], [
        ('Which is fastest for reading item number 500?', 'Linked list', 'Array', 'Stack', 'Queue', 'B'),
        ('How many parents does a tree node have, at most?', 'One', 'Two', 'Three', 'Any number', 'A'),
        ('What does a linked list item hold besides its value?', 'Its index', 'The length', 'A link to the next item', 'Nothing', 'C'),
    ]),
    ('Sample: Engineering Mathematics', 'Mathematics', 0, '#2e6b3e', [
        ('Calculus', [
            ('Derivatives', 'The derivative is the rate at which a function changes.', 25, 5, True),
            ('Integrals', 'An integral adds up a function over an interval.', None, 3, True)]),
    ], [
        ('What is the derivative of x squared?', 'x', '2x', '2', 'x cubed', 'B'),
        ('What is the integral of 1 with respect to x?', '0', '1', 'x + C', 'x squared + C', 'C'),
    ]),
    ('Sample: Organic Chemistry (paid)', 'Chemistry', 2500, '#7a2e4d', [
        ('Start', [('Carbon', 'Carbon forms four bonds.', 20, 2, True)]),
    ], [
        ('How many bonds does carbon form?', 'One', 'Two', 'Three', 'Four', 'D'),
    ]),
]


def make_card(path, title, colour):
    image = Image.new('RGB', (640, 360), colour)
    ImageDraw.Draw(image).text((320, 70), title, fill='white', anchor='mm', font=ImageFont.load_default(size=32))
    image.save(path)


def make_video(path, card, seconds):
    """The title card with a running clock and a tone, so seeking is visible."""
    subprocess.run([
        'ffmpeg', '-v', 'error', '-y', '-loop', '1', '-i', str(card),
        '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=25', '-f', 'lavfi', '-i', 'sine=frequency=440',
        '-filter_complex', '[0][1]overlay=160:140,format=yuv420p[v]', '-map', '[v]', '-map', '2:a',
        '-t', str(seconds), '-r', '25', '-c:v', 'libx264', '-preset', 'veryfast', '-c:a', 'aac', '-b:a', '64k',
        '-movflags', '+faststart', str(path),
    ], check=True, timeout=60)


def make_pdf(path, title, text, pages):
    pdf = canvas.Canvas(str(path), pagesize=A4)
    pdf.setTitle(title)
    for page in range(1, pages + 1):
        pdf.setFont('Helvetica-Bold', 22)
        pdf.drawString(60, 770, title)
        pdf.setFont('Helvetica', 13)
        pdf.drawString(60, 730, text)
        pdf.drawString(60, 700, f'Sample notes, page {page} of {pages}.')
        pdf.showPage()
    pdf.save()


class Command(BaseCommand):
    help = 'Add (or --remove) sample courses, videos, PDFs and tests'

    def add_arguments(self, parser):
        parser.add_argument('--remove', action='store_true')

    def handle(self, *args, **options):
        if options['remove']:
            return self._remove()
        with tempfile.TemporaryDirectory() as folder:
            self.folder = Path(folder)
            try:
                with transaction.atomic():
                    self._add()
            except (FileNotFoundError, subprocess.SubprocessError) as exc:
                raise CommandError(f'Could not make a sample video with ffmpeg: {exc}')

    def _add(self):
        teacher, created = User.objects.get_or_create(email=TEACHER, defaults={
            'full_name': 'Sample Teacher', 'role': 'INSTRUCTOR', 'is_verified': True})
        if created:
            teacher.set_unusable_password()
            teacher.save()
        for title, category, price, colour, sections, questions in COURSES:
            if Course.objects.filter(instructor=teacher, title=title).exists():
                self.stdout.write(f'Already there: {title}')
                continue
            card = self.folder / 'card.png'
            make_card(card, title, colour)
            category = Category.objects.filter(name=category).first() or Category.objects.create(name=category)
            course = Course(title=title, description=f'{title}. Made-up content for testing.', instructor=teacher,
                            category=category, price=price, is_published=True)
            with card.open('rb') as f:
                course.thumbnail.save('sample.png', File(f), save=True)
            for order, (section_title, lessons) in enumerate(sections):
                section = CourseSection.objects.create(course=course, title=section_title, order=order)
                for number, lesson in enumerate(lessons):
                    self._lesson(teacher, section, number, colour, *lesson)
            exam = CBTExam.objects.create(course=course, title=f'{title} quiz', duration_minutes=5,
                                          total_questions=len(questions), pass_score=50)
            Question.objects.bulk_create(
                Question(exam=exam, order=n, text=text, option_a=a, option_b=b, option_c=c, option_d=d, correct_option=right)
                for n, (text, a, b, c, d, right) in enumerate(questions, 1))
            self.stdout.write(self.style.SUCCESS(f'Added: {title}'))

    def _lesson(self, teacher, section, order, colour, title, text, seconds, pages, downloadable):
        lesson = Lesson.objects.create(section=section, title=title, order=order, content=f'<h2>{title}</h2><p>{text}</p>')
        if seconds:
            card, path = self.folder / 'lesson.png', self.folder / 'lesson.mp4'
            make_card(card, title, colour)
            make_video(path, card, seconds)
            with path.open('rb') as f:
                Video(lesson=lesson, title=f'{title} explained', description=text, status='approved',
                      uploaded_by=teacher, video_file=File(f, name='sample.mp4')).save()
        path = self.folder / 'notes.pdf'
        make_pdf(path, f'{title} notes', text, pages)
        with path.open('rb') as f:
            PDFMaterial(lesson=lesson, title=f'{title} notes', description=text, is_downloadable=downloadable,
                        uploaded_by=teacher, pdf_file=File(f, name='sample.pdf')).save()

    def _remove(self):
        teacher = User.objects.filter(email=TEACHER).first()
        if teacher is None:
            self.stdout.write('There is no sample data.')
            return
        courses = Course.objects.filter(instructor=teacher)
        files = [v.video_file for v in Video.objects.filter(uploaded_by=teacher)]
        files += [p.pdf_file for p in PDFMaterial.objects.filter(uploaded_by=teacher)]
        files += [c.thumbnail for c in courses if c.thumbnail]
        count = courses.count()
        teacher.delete()
        for file in files:
            file.storage.delete(file.name)
        self.stdout.write(self.style.SUCCESS(f'Removed {count} sample courses and {len(files)} files.'))
