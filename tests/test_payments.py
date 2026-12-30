import hashlib
import hmac
import json
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.authentication.models import User
from apps.courses.models import Course, CourseEnrollment
from apps.notifications.models import Notification
from apps.payments import monnify
from apps.payments.models import Transaction

LIVE = dict(MONNIFY_API_KEY='key', MONNIFY_SECRET_KEY='secret', MONNIFY_CONTRACT_CODE='123',
            MONNIFY_BASE_URL='https://api.monnify.com')
HOOK = '/api/payments/webhook/monnify/'


class Reply:
    def __init__(self, body, status=200):
        self.body, self.status_code, self.ok = body, status, status < 400

    def json(self):
        return {'requestSuccessful': self.ok, 'responseMessage': 'm', 'responseBody': self.body}


class FakeMonnify:
    """Answers in the shapes of Monnify's reference pages."""
    def __init__(self):
        self.calls, self.payments, self.down = [], {}, False

    def __call__(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if self.down:
            raise monnify.requests.ConnectionError()
        if url.endswith('/auth/login'):
            return Reply({'accessToken': 'token', 'expiresIn': 3600})
        if url.endswith('/init-transaction'):
            sent = kwargs['json']
            self.payments[sent['paymentReference']] = {
                'paymentReference': sent['paymentReference'], 'paymentStatus': 'PENDING', 'currency': 'NGN'}
            return Reply({'checkoutUrl': 'https://pay.example/x', 'transactionReference': 'MNFY|1'})
        return Reply(self.payments.get(kwargs['params']['paymentReference']) or {}, 200)


@override_settings(**LIVE)
class PaymentTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.monnify = FakeMonnify()
        patcher = patch('apps.payments.monnify.requests.request', self.monnify)
        patcher.start()
        self.addCleanup(patcher.stop)
        teacher = User.objects.create(email='t@example.com', full_name='T', role='INSTRUCTOR')
        self.student = User.objects.create(email='s@example.com', full_name='S', is_verified=True)
        self.course = Course.objects.create(title='C', description='d', instructor=teacher, price=2500, is_published=True)
        self.client.force_authenticate(self.student)

    def buy(self):
        return self.client.post('/api/payments/checkout/', {'course_id': self.course.id}, format='json')

    def verify(self, reference):
        return self.client.get(f'/api/payments/verify/{reference}/')

    def pay(self, reference, amount='2500.00', status='PAID', **more):
        self.monnify.payments[reference].update(paymentStatus=status, amountPaid=amount, **more)

    def hook(self, reference, secret='secret', signed=True):
        body = json.dumps({'eventType': 'SUCCESSFUL_TRANSACTION', 'eventData': {'paymentReference': reference}})
        sign = hmac.new(secret.encode(), body.encode(), hashlib.sha512).hexdigest()
        headers = {'HTTP_MONNIFY_SIGNATURE': sign} if signed else {}
        self.client.force_authenticate(None)
        reply = self.client.post(HOOK, body, content_type='application/json', **headers)
        self.client.force_authenticate(self.student)
        return reply

    def enrolled(self):
        return CourseEnrollment.objects.filter(student=self.student, course=self.course).count()

    def test_paying_opens_the_course_once(self):
        reply = self.buy()
        self.assertEqual((reply.status_code, reply.data['checkout_url']), (200, 'https://pay.example/x'))
        sent = self.monnify.calls[-1][2]['json']
        self.assertEqual((sent['amount'], sent['currencyCode'], sent['contractCode']), (2500.0, 'NGN', '123'))
        self.assertTrue(sent['redirectUrl'].endswith('/api/payments/done/'))
        reference = reply.data['reference']
        self.assertEqual(self.verify(reference).data['status'], 'PENDING')
        self.assertEqual(self.enrolled(), 0)
        self.pay(reference)
        for _ in range(2):
            self.assertEqual(self.verify(reference).data['status'], 'SUCCESS')
            self.assertEqual(self.hook(reference).status_code, 200)
        self.assertEqual((self.enrolled(), Notification.objects.count()), (1, 1))
        history = self.client.get('/api/payments/history/').data['results']
        self.assertEqual([(t['status'], t['course_title'], t['gateway']) for t in history], [('SUCCESS', 'C', 'MONNIFY')])

    def test_webhook_alone_is_enough(self):
        reference = self.buy().data['reference']
        self.pay(reference)
        self.assertEqual(self.hook(reference).status_code, 200)
        self.assertEqual(self.enrolled(), 1)

    def test_a_webhook_cannot_claim_a_payment_that_did_not_happen(self):
        reference = self.buy().data['reference']
        self.assertEqual(self.hook(reference).status_code, 200)
        self.assertEqual(self.enrolled(), 0)

    def test_forged_and_unsigned_webhooks_are_refused(self):
        reference = self.buy().data['reference']
        self.pay(reference)
        self.assertEqual(self.hook(reference, secret='guess').status_code, 400)
        self.assertEqual(self.hook(reference, signed=False).status_code, 400)
        self.assertEqual(self.enrolled(), 0)
        with override_settings(MONNIFY_BASE_URL='https://sandbox.monnify.com'):
            self.assertEqual(self.hook(reference, signed=False).status_code, 200)

    def test_wrong_amount_currency_or_reference_does_not_count(self):
        for change in ({'amount': '2499.99'}, {'currency': 'USD'}, {'status': 'PARTIALLY_PAID'},
                       {'paymentReference': 'other'}, {'amount': None}):
            with self.subTest(change):
                reference = self.buy().data['reference']
                self.pay(reference, **change)
                self.assertEqual(self.verify(reference).data['status'], 'PENDING')
                self.assertEqual(self.enrolled(), 0)
                Transaction.objects.all().delete()

    def test_paid_late_after_expiring(self):
        reference = self.buy().data['reference']
        self.pay(reference, status='EXPIRED')
        self.assertEqual(self.verify(reference).data['status'], 'FAILED')
        self.pay(reference, amount='3000')
        self.assertEqual(self.verify(reference).data['status'], 'SUCCESS')

    def test_buying_again_after_paying_does_not_charge_twice(self):
        self.pay(self.buy().data['reference'])
        again = self.buy()
        self.assertEqual((again.status_code, again.data['message']), (400, 'Already enrolled'))
        self.assertEqual((self.enrolled(), Transaction.objects.count()), (1, 1))

    def test_a_refund_is_never_undone(self):
        reference = self.buy().data['reference']
        self.pay(reference)
        Transaction.objects.update(status='REFUNDED')
        self.hook(reference)
        self.assertEqual(self.verify(reference).data['status'], 'REFUNDED')
        self.assertEqual(self.enrolled(), 0)

    def test_someone_elses_payment_is_not_found(self):
        reference = self.buy().data['reference']
        self.client.force_authenticate(User.objects.create(email='x@example.com', full_name='X'))
        self.assertEqual(self.verify(reference).status_code, 404)

    def test_monnify_down(self):
        reference = self.buy().data['reference']
        self.monnify.down = True
        with self.assertLogs('apps.payments.views', 'WARNING'):
            self.assertEqual(self.buy().status_code, 502)
            self.assertEqual(self.verify(reference).status_code, 502)
            self.assertEqual(self.hook(reference).status_code, 503)
        self.assertEqual(Transaction.objects.count(), 1)

    @override_settings(MONNIFY_API_KEY='')
    def test_not_set_up(self):
        self.assertEqual(self.buy().status_code, 501)
        self.assertFalse(Transaction.objects.exists())

    def test_an_old_token_is_replaced(self):
        cache.set(monnify.TOKEN, 'old')
        real = self.monnify

        def expired(method, url, **kwargs):
            if kwargs.get('headers', {}).get('Authorization') == 'Bearer old':
                return Reply(None, 401)
            return real(method, url, **kwargs)
        with patch('apps.payments.monnify.requests.request', expired):
            self.assertEqual(self.buy().status_code, 200)

    def test_done_page(self):
        self.assertContains(self.client.get('/api/payments/done/'), 'Tellect Campus')
