"""Sends email through Brevo over HTTPS, because Render's free plan blocks the
usual email ports. Used when BREVO_API_KEY is set."""
from email.utils import parseaddr

import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend


def _person(address):
    name, email = parseaddr(address)
    return {'name': name, 'email': email} if name else {'email': email}


class EmailBackend(BaseEmailBackend):
    def send_messages(self, messages):
        sent = 0
        for message in messages or []:
            try:
                requests.post(
                    'https://api.brevo.com/v3/smtp/email',
                    headers={'api-key': settings.BREVO_API_KEY},
                    json={
                        'sender': _person(message.from_email),
                        'to': [_person(address) for address in message.to],
                        'subject': message.subject,
                        'textContent': message.body,
                    },
                    timeout=settings.EMAIL_TIMEOUT,
                ).raise_for_status()
                sent += 1
            except requests.RequestException:
                if not self.fail_silently:
                    raise
        return sent
