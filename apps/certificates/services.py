import io
from django.core.files.base import ContentFile
from apps.notifications.utils import create_notification


def generate_certificate_pdf(certificate):
    """Render a simple PDF certificate. Returns True if file saved."""
    try:
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.pdfgen import canvas
    except ImportError:
        return False
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=landscape(A4))
    width, height = landscape(A4)
    c.setFont('Helvetica-Bold', 28)
    c.drawCentredString(width / 2, height - 120, 'Certificate of Completion')
    c.setFont('Helvetica', 16)
    c.drawCentredString(width / 2, height - 180, 'This certifies that')
    c.setFont('Helvetica-Bold', 22)
    c.drawCentredString(width / 2, height - 220, certificate.student.full_name or certificate.student.email)
    c.setFont('Helvetica', 16)
    c.drawCentredString(width / 2, height - 260, f'has completed {certificate.course.title}')
    c.setFont('Helvetica', 12)
    c.drawCentredString(width / 2, height - 300, f'Certificate No: {certificate.certificate_number}')
    c.drawCentredString(width / 2, height - 320, f'Verification: {certificate.verification_code}')
    c.drawCentredString(width / 2, height - 360, f'Issued: {certificate.issued_at:%Y-%m-%d}')
    c.showPage()
    c.save()
    buf.seek(0)
    certificate.pdf_file.save(f'{certificate.certificate_number}.pdf', ContentFile(buf.read()), save=True)
    return True


def notify_certificate(certificate):
    create_notification(
        certificate.student,
        'Certificate issued',
        f'Your certificate for {certificate.course.title} is ready.',
        notification_type='success',
    )
