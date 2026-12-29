import logging

from apps.authentication.models import User
from apps.notifications.utils import create_notification

logger = logging.getLogger(__name__)


def notify_audience(announcement):
    """Put a published announcement in the inbox of everyone it is meant for."""
    try:
        users = User.objects.filter(is_active=True, is_verified=True)
        role = {'STUDENTS': 'STUDENT', 'INSTRUCTORS': 'INSTRUCTOR'}.get(announcement.target_audience)
        if role:
            users = users.filter(role=role)
        for user in users.iterator(chunk_size=500):
            create_notification(
                user, f'New announcement: {announcement.title}'[:255],
                (announcement.content or '')[:200],
                notification_type='info',
            )
    except Exception:
        logger.exception('Could not notify everyone about announcement %s', announcement.pk)
