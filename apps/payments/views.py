import json
import logging
import uuid
from datetime import timedelta

from django.http import HttpResponse
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.courses.models import Course, CourseEnrollment
from . import monnify
from .confirm import confirm_payment
from .models import Transaction
from .serializers import CheckoutRequestSerializer, TransactionSerializer

logger = logging.getLogger(__name__)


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

        if course.price is None or course.price <= 0:
            return Response({'error': 'This course is free. Use enroll instead.'}, status=status.HTTP_400_BAD_REQUEST)
        if not monnify.is_enabled():
            return Response({'error': 'Payments are not available yet.'}, status=status.HTTP_501_NOT_IMPLEMENTED)

        # They may have paid already and closed the page. Do not take it twice.
        recent = Transaction.objects.filter(
            user=request.user, course=course, gateway='MONNIFY', status__in=['PENDING', 'FAILED'],
            created_at__gte=timezone.now() - timedelta(days=1))[:3]
        for earlier in recent:
            try:
                confirm_payment(earlier.reference)
            except monnify.MonnifyError:
                logger.warning('Could not check the earlier payment %s', earlier.reference)
        if CourseEnrollment.objects.filter(student=request.user, course=course).exists():
            return Response({'message': 'Already enrolled'}, status=status.HTTP_400_BAD_REQUEST)

        txn = Transaction.objects.create(
            user=request.user, course=course, amount=course.price, reference=f'TC_{uuid.uuid4().hex}')
        try:
            url = monnify.start(txn, request.build_absolute_uri(reverse('payment-done')))
        except monnify.MonnifyError:
            logger.exception('Could not start a payment')
            txn.delete()  # nobody was given a page to pay on
            return Response({'error': 'We could not reach the payment service. Please try again.'},
                            status=status.HTTP_502_BAD_GATEWAY)
        return Response({
            'message': 'Checkout initiated',
            'checkout_url': url,
            'reference': txn.reference,
            'amount': str(txn.amount),
        })


class VerifyTransactionView(APIView):
    """The app calls this when the student comes back from paying."""
    permission_classes = [IsAuthenticated]

    def get(self, request, reference):
        if not Transaction.objects.filter(reference=reference, user=request.user).exists():
            return Response({'error': 'Transaction not found.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            txn = confirm_payment(reference)
        except monnify.MonnifyError:
            logger.exception('Could not check a payment')
            return Response({'error': 'We could not check your payment yet. Please try again.'},
                            status=status.HTTP_502_BAD_GATEWAY)
        return Response({'status': txn.status, 'reference': reference})


class MonnifyWebhookView(APIView):
    """Monnify says something happened to a payment. We then ask it what."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def post(self, request):
        signature = request.headers.get('monnify-signature')
        # Monnify does not sign sandbox messages.
        unsigned_test = signature is None and monnify.is_sandbox()
        if not unsigned_test and not monnify.signature_matches(request.body, signature):
            return Response({'error': 'Invalid signature'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            reference = json.loads(request.body)['eventData']['paymentReference']
        except (ValueError, KeyError, TypeError):
            return Response({'status': 'ignored'})
        try:
            confirm_payment(str(reference))
        except Transaction.DoesNotExist:
            pass
        except monnify.MonnifyError:
            logger.exception('Could not check a payment after a webhook')
            return Response({'status': 'retry'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({'status': 'success'})


def payment_done(request):
    """Where Monnify sends the browser afterwards, whatever the outcome."""
    return HttpResponse(
        '<!doctype html><html lang="en"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Tellect Campus</title><body style="font-family:sans-serif;background:#004B24;color:#fff;'
        'display:grid;place-items:center;min-height:100vh;margin:0;text-align:center"><main style="padding:24px">'
        '<h1>All done here</h1><p>Go back to the Tellect Campus app. It will check your payment and open your '
        'course.</p></main></body></html>')


class TransactionHistoryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        transactions = Transaction.objects.filter(user=request.user).select_related('course')
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(transactions, request)
        return paginator.get_paginated_response(TransactionSerializer(page, many=True).data)
