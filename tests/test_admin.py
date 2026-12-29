from django.contrib import admin
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.authentication.models import User
from apps.courses.models import Course, CourseSection, Lesson
from apps.pdfs.models import PDFMaterial

PLAIN_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}


@override_settings(SECURE_SSL_REDIRECT=False)
class AdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create(
            email='a@example.com', full_name='A', role='ADMIN', is_staff=True, is_superuser=True)
        course = Course.objects.create(title='C', description='', instructor=cls.admin)
        section = CourseSection.objects.create(course=course, title='S')
        cls.lesson = Lesson.objects.create(section=section, title='L')

    def setUp(self):
        with_storage = self.settings(STORAGES=PLAIN_STORAGES)
        with_storage.enable()
        self.addCleanup(with_storage.disable)
        self.client.force_login(self.admin)

    def test_every_list_and_add_page_opens(self):
        for model, model_admin in admin.site._registry.items():
            name = f'admin:{model._meta.app_label}_{model._meta.model_name}'
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(f'{name}_changelist')).status_code, 200)
                add = self.client.get(reverse(f'{name}_add'))
                # Some library models cannot be added by hand.
                self.assertIn(add.status_code, (200, 403) if 'token_blacklist' in name else (200,))

    def test_pdf_can_be_added(self):
        url = reverse('admin:pdfs_pdfmaterial_add')
        self.assertEqual(self.client.get(url).context['adminform'].form.initial['uploaded_by'], self.admin.pk)
        reply = self.client.post(url, {
            'lesson': self.lesson.pk, 'title': 'Notes', 'uploaded_by': self.admin.pk,
            'pdf_file': SimpleUploadedFile('n.pdf', b'%PDF-1.4', content_type='application/pdf'),
        })
        self.assertRedirects(reply, reverse('admin:pdfs_pdfmaterial_changelist'))
        self.assertEqual(PDFMaterial.objects.get().lesson, self.lesson)
