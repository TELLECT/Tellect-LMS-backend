import hashlib
import hmac
import json
import uuid
from decimal import Decimal
from django.conf import settings
from django.db import transaction as db_transaction
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.pagination import PageNumberPagination
from apps.courses.models import Course, CourseEnrollment
from apps.notifications.utils import create_notification
from .models import Transaction
from .serializers import CheckoutRequestSerializer, TransactionSerializer


def _verify_paystack_signature(payload: bytes, signature: str) -> bool:
    secret = getattr(settings, 'PAYSTACK_SECRET_KEY', '') or ''
    if not secret:
        return False
    expected = hmac.new(secret.encode('utf-8'), payload, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature or '')


class CheckoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = CheckoutRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            course = Course.objects.get(id=serializer.validated_data['course_id'], is_active=True, is_published=True)
        except Course.DoesNotExist:
            return Response({'error': 'Course not found'}, status=status.HTTP_404_NOT_FOUND)

        if CourseEnrollment.objects.filter(student=request.user, course=course).exists():
            return Response({'message': 'Already enrolled'}, status=status.HTTP_400_BAD_REQUEST)

        if course.price is None or course.price <= 0:
            return Response({'error': 'This course is free. Use enroll instead.'}, status=status.HTTP_400_BAD_REQUEST)

        reference = f"PS_{uuid.uuid4().hex[:12].upper()}"
        amount = course.price

        txn = Transaction.objects.create(
            user=request.user,
            course=course,
            amount=amount,
            reference=reference,
            gateway='PAYSTACK',
            status='PENDING'
        )

        if getattr(settings, 'PAYSTACK_MOCK_MODE', False):
            checkout_url = f"https://checkout.paystack.com/{reference}"
            return Response({
                'message': 'Checkout initiated (mock mode)',
                'checkout_url': checkout_url,
                'reference': reference,
                'amount': str(amount),
                'mock': True,
            }, status=status.HTTP_200_OK)

        # Real Paystack initialize.
        import requests
        try:
            resp = requests.post(
                'https://api.paystack.co/transaction/initialize',
                headers={'Authorization': f'Bearer {settings.PAYSTACK_SECRET_KEY}'},
                json={
                    'email': request.user.email,
                    'amount': int(Decimal(amount) * 100),
                    'reference': reference,
                    'callback_url': request.data.get('callback_url'),
                    'metadata': {'course_id': course.id, 'user_id': request.user.id},
                },
                timeout=15,
            )
            payload = resp.json()
        except Exception:
            txn.status = 'FAILED'
            txn.save(update_fields=['status'])
            return Response({'error': 'Payment provider unreachable.'}, status=status.HTTP_502_BAD_GATEWAY)
        if resp.status_code != 200 or not payload.get('status'):
            txn.status = 'FAILED'
            txn.save(update_fields=['status'])
            return Response({'error': 'Could not initialize payment.'}, status=status.HTTP_502_BAD_GATEWAY)
        data = payload.get('data', {})
        return Response({
            'message': 'Checkout initiated',
            'checkout_url': data.get('authorization_url'),
            'reference': reference,
            'amount': str(amount),
        }, status=status.HTTP_200_OK)


class VerifyTransactionView(APIView):
    """Client calls this after Paystack redirect to confirm payment server-side."""
    permission_classes = [IsAuthenticated]

    def get(self, request, reference):
        try:
            txn = Transaction.objects.select_related('course').get(reference=reference, user=request.user)
        except Transaction.DoesNotExist:
            return Response({'error': 'Transaction not found.'}, status=status.HTTP_404_NOT_FOUND)
        if txn.status in ('SUCCESS', 'REFUNDED'):
            return Response({'status': txn.status, 'reference': reference})
        if getattr(settings, 'PAYSTACK_MOCK_MODE', False):
            return Response({'status': txn.status, 'reference': reference, 'mock': True})
        import requests
        try:
            resp = requests.get(
                f'https://api.paystack.co/transaction/verify/{reference}',
                headers={'Authorization': f'Bearer {settings.PAYSTACK_SECRET_KEY}'},
                timeout=15,
            )
            payload = resp.json()
        except Exception:
            return Response({'error': 'Verification unavailable.'}, status=status.HTTP_502_BAD_GATEWAY)
        data = payload.get('data', {})
        if payload.get('status') and data.get('status') == 'success':
            paid = Decimal(data.get('amount', 0)) / 100
            if paid < txn.amount:
                return Response({'error': 'Amount mismatch.'}, status=status.HTTP_400_BAD_REQUEST)
            with db_transaction.atomic():
                txn.status = 'SUCCESS'
                txn.save(update_fields=['status'])
                CourseEnrollment.objects.get_or_create(student=txn.user, course=txn.course)
            create_notification(txn.user, 'Enrollment successful', f'You have been enrolled in {txn.course.title}.', notification_type='success')
            return Response({'status': 'SUCCESS', 'reference': reference})
        return Response({'status': txn.status, 'reference': reference})


class PaystackWebhookView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        payload = request.body
        signature = request.headers.get('x-paystack-signature')

        if not signature:
            return Response({'error': 'Missing signature'}, status=status.HTTP_400_BAD_REQUEST)

        if getattr(settings, 'PAYSTACK_MOCK_MODE', False) and signature == 'test-signature':
            pass
        elif not _verify_paystack_signature(payload, signature):
            return Response({'error': 'Invalid signature'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            event_data = json.loads(payload)
        except json.JSONDecodeError:
            return Response({'error': 'Invalid payload'}, status=status.HTTP_400_BAD_REQUEST)

        event = event_data.get('event')

        if event == 'charge.success':
            data = event_data.get('data', {})
            reference = data.get('reference')
            if not reference:
                return Response({'status': 'ignored'}, status=status.HTTP_200_OK)
            paid_kobo = data.get('amount')
            try:
                with db_transaction.atomic():
                    txn = Transaction.objects.select_for_update().get(reference=reference)
                    # A repeated event must not undo a refund.
                    if txn.status in ('SUCCESS', 'REFUNDED'):
                        return Response({'status': 'success'}, status=status.HTTP_200_OK)
                    # Amount check: Paystack sends kobo.
                    if paid_kobo is not None:
                        expected_kobo = int(Decimal(txn.amount) * 100)
                        try:
                            if int(paid_kobo) < expected_kobo:
                                txn.status = 'FAILED'
                                txn.save(update_fields=['status'])
                                return Response({'status': 'success'}, status=status.HTTP_200_OK)
                        except (TypeError, ValueError):
                            pass
                    txn.status = 'SUCCESS'
                    txn.save(update_fields=['status'])
                    CourseEnrollment.objects.get_or_create(student=txn.user, course=txn.course)
                    create_notification(
                        txn.user,
                        'Enrollment successful',
                        f'You have been enrolled in {txn.course.title}.',
                        notification_type='success',
                    )
            except Transaction.DoesNotExist:
                pass

        return Response({'status': 'success'}, status=status.HTTP_200_OK)


class TransactionHistoryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        transactions = Transaction.objects.filter(user=request.user).select_related('course')
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(transactions, request)
        serializer = TransactionSerializer(page if page is not None else transactions, many=True)
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response(serializer.data)
