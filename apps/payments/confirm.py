import logging
from decimal import Decimal, InvalidOperation

from django.db import transaction

from apps.courses.models import CourseEnrollment
from apps.notifications.utils import create_notification
from . import monnify
from .models import Transaction

logger = logging.getLogger(__name__)
FINAL = ('SUCCESS', 'REFUNDED')


def confirm_payment(reference):
    """Asks Monnify about a payment and, when it is fully paid, opens the course.

    This is the only thing that does. Neither the app nor a webhook is believed.
    Raises Transaction.DoesNotExist or MonnifyError.
    """
    txn = Transaction.objects.get(reference=reference)
    if txn.status in FINAL:
        return txn
    if txn.gateway != 'MONNIFY':
        return txn
    found = monnify.look_up(reference)
    state = found.get('paymentStatus')
    with transaction.atomic():
        txn = Transaction.objects.select_for_update().get(pk=txn.pk)
        if txn.status in FINAL:  # another request got here first
            return txn
        if state in ('PAID', 'OVERPAID'):
            if found.get('paymentReference') != reference or not _covers(found, txn.amount):
                logger.error('Payment %s does not match what Monnify reports; left unpaid', reference)
                return txn
            txn.status = 'SUCCESS'
            txn.save(update_fields=['status', 'updated_at'])
            CourseEnrollment.objects.get_or_create(student=txn.user, course=txn.course)
            create_notification(txn.user, 'Payment received', f'{txn.course.title} is now open for you.',
                                notification_type='success')
        elif state in ('FAILED', 'EXPIRED', 'CANCELLED', 'ABANDONED'):
            # Not final: a late transfer can still turn it into PAID.
            txn.status = 'FAILED'
            txn.save(update_fields=['status', 'updated_at'])
        elif state == 'PARTIALLY_PAID':
            logger.warning('Payment %s is only partly paid', reference)
    return txn


def _covers(found, price):
    if (found.get('currency') or found.get('currencyCode')) != 'NGN':
        return False
    try:
        return Decimal(str(found.get('amountPaid'))) >= price
    except InvalidOperation:
        return False
