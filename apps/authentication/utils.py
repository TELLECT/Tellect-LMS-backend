from django.conf import settings
from django.core.mail import send_mail


def send_otp_email(user, code, purpose='verify'):
    subject = 'Verify your Tellect LMS email' if purpose == 'verify' else 'Your Tellect LMS password reset code'
    message = (
        f'Hi {user.full_name},\n\n'
        f'Your Tellect LMS {purpose} code is: {code}\n'
        f'It expires in 10 minutes and locks after 5 wrong attempts.\n\n'
        f'If you did not request this, ignore this email.'
    )
    send_mail(
        subject,
        message,
        getattr(settings, 'DEFAULT_FROM_EMAIL', 'no-reply@tellect.com'),
        [user.email],
        fail_silently=True,
    )
