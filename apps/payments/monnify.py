"""The three Monnify calls we need. Every failure is a MonnifyError."""
import hashlib
import hmac

import requests
from django.conf import settings
from django.core.cache import cache

TOKEN = 'monnify_token'


class MonnifyError(Exception):
    pass


def is_enabled():
    return all([settings.MONNIFY_API_KEY, settings.MONNIFY_SECRET_KEY, settings.MONNIFY_CONTRACT_CODE])


def is_sandbox():
    return 'sandbox' in settings.MONNIFY_BASE_URL


def _send(method, path, **kwargs):
    try:
        reply = requests.request(method, settings.MONNIFY_BASE_URL + path, timeout=15, **kwargs)
        data = reply.json()
    except (requests.RequestException, ValueError) as exc:
        raise MonnifyError(f'{path}: {type(exc).__name__}') from exc
    if reply.status_code == 401:
        return None
    if not reply.ok or not isinstance(data, dict) or not data.get('requestSuccessful'):
        message = data.get('responseMessage') if isinstance(data, dict) else None
        raise MonnifyError(f'{path}: {reply.status_code} {message}')
    return data.get('responseBody') or {}


def _token():
    token = cache.get(TOKEN)
    if not token:
        body = _send('POST', '/api/v1/auth/login', auth=(settings.MONNIFY_API_KEY, settings.MONNIFY_SECRET_KEY))
        token = (body or {}).get('accessToken')
        if not token:
            raise MonnifyError('Login refused. Check the API key and secret.')
        cache.set(TOKEN, token, 40 * 60)  # it lasts an hour
    return token


def _call(method, path, **kwargs):
    for _ in range(2):
        body = _send(method, path, headers={'Authorization': f'Bearer {_token()}'}, **kwargs)
        if body is not None:
            return body
        cache.delete(TOKEN)
    raise MonnifyError(f'{path}: login refused')


def start(txn, redirect_url):
    """Returns the page where the student pays."""
    body = _call('POST', '/api/v1/merchant/transactions/init-transaction', json={
        'amount': float(txn.amount),
        'currencyCode': 'NGN',
        'contractCode': settings.MONNIFY_CONTRACT_CODE,
        'customerName': txn.user.full_name,
        'customerEmail': txn.user.email,
        'paymentReference': txn.reference,
        'paymentDescription': txn.course.title[:100],
        'redirectUrl': redirect_url,
        'paymentMethods': ['CARD', 'ACCOUNT_TRANSFER'],
    })
    if not body.get('checkoutUrl'):
        raise MonnifyError('No checkoutUrl in the reply')
    return body['checkoutUrl']


def look_up(reference):
    """What Monnify knows about a payment: paymentStatus, amountPaid, currency."""
    return _call('GET', '/api/v2/merchant/transactions/query', params={'paymentReference': reference})


def signature_matches(payload, signature):
    expected = hmac.new(settings.MONNIFY_SECRET_KEY.encode(), payload, hashlib.sha512).hexdigest()
    return bool(settings.MONNIFY_SECRET_KEY) and hmac.compare_digest(expected.encode(), (signature or '').encode())
