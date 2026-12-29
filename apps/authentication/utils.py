import logging

from django.conf import settings
from django.core.mail import send_mail
from rest_framework.exceptions import APIException

logger = logging.getLogger(__name__)


class EmailNotSent(APIException):
    status_code = 503
    default_detail = 'We could not send the email. Please try again in a few minutes.'



def send_otp_email(user, code, purpose='verify'):
    subject = 'Verify your Tellect Campus email' if purpose == 'verify' else 'Your Tellect Campus password reset code'
    message = (
        f'Hi {user.full_name},\n\n'
        f'Your Tellect Campus {purpose} code is: {code}\n'
        f'It expires in 10 minutes and locks after 5 wrong attempts.\n\n'
        f'If you did not request this, ignore this email.'
    )
    try:
        send_mail(
            subject,
            message,
            getattr(settings, 'DEFAULT_FROM_EMAIL', 'no-reply@tellect.com'),
            [user.email],
        )
    except Exception as exc:
        # Whoever is waiting for the code must know it is not coming.
        logger.exception('Could not send a %s code', purpose)
        raise EmailNotSent() from exc
