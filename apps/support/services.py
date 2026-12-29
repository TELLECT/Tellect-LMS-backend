from apps.notifications.utils import create_notification


def after_staff_reply(reply):
    """Move the request on and tell the student they have an answer."""
    ticket = reply.ticket
    if ticket.status == 'open':
        ticket.status = 'in_progress'
    ticket.save()
    create_notification(ticket.user, 'Support replied', f'About: {ticket.subject}'[:200])
