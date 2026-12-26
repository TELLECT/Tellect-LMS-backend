"""Request logging middleware.

SECURITY: never log request bodies, query params, or headers - they may
contain passwords, OTPs, tokens, or PII. Logs method + path + status only.
Enable only for local debugging via REQUEST_DEBUG_MIDDLEWARE.
"""

import logging

logger = logging.getLogger(__name__)


class RequestUrlPrintMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # Safe: no body, no query dict, no headers.
        logger.info(
            "%s %s -> %s",
            request.method,
            request.path,
            getattr(response, "status_code", "?"),
        )
        return response
