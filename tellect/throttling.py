"""Rate limits that a caller cannot dodge by faking its address.

DRF's own throttles trust the whole X-Forwarded-For header, which anyone can
send. Here the address comes only from the header named in CLIENT_IP_HEADER,
which our host sets itself, or else from the connection.
"""
from django.conf import settings
from rest_framework import throttling


class _RealAddress:
    def get_ident(self, request):
        header = settings.CLIENT_IP_HEADER
        return (header and request.META.get(header)) or request.META.get('REMOTE_ADDR')


class AnonThrottle(_RealAddress, throttling.AnonRateThrottle):
    pass


class UserThrottle(_RealAddress, throttling.UserRateThrottle):
    pass


class ScopedThrottle(_RealAddress, throttling.ScopedRateThrottle):
    pass


class AccountThrottle(throttling.SimpleRateThrottle):
    """Tries against one email address, wherever they come from. This protects
    an account even from someone with many addresses."""
    scope = 'account'

    def get_cache_key(self, request, view):
        email = request.data.get('email') if hasattr(request.data, 'get') else None
        if not isinstance(email, str) or not email.strip():
            return None
        return self.cache_format % {
            'scope': f'{self.scope}_{view.throttle_scope}', 'ident': email.strip().lower()[:254]}
