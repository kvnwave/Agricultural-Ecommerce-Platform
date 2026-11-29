"""Cache-backed request throttles for the marketplace's write endpoints.

allauth rate-limits the authentication flows. These limits cover the
state-changing views it does not own: saving a listing, publishing or editing
one, and replacing an avatar. Counters live in the shared database cache, so
they hold across worker processes.
"""

import logging

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse

logger = logging.getLogger(__name__)


def _identity(request):
    """Key signed-in requests by account and anonymous ones by address."""

    if request.user.is_authenticated:
        return f"user:{request.user.pk}"
    # Remote address only: X-Forwarded-For is attacker-controlled unless the
    # proxy overwrites it, and the throttled views are login-gated anyway.
    return f"ip:{request.META.get('REMOTE_ADDR', '')}"


def throttle_response(request, scope, message):
    """Count one request; return a 429 once the scope's rate is used up.

    Returns ``None`` while the caller is under the limit. Rates come from
    ``settings.THROTTLE_RATES`` as ``(requests, window_seconds)``, so a
    deployment can tune them and tests can shrink them with
    ``override_settings``.
    """

    try:
        limit, window_seconds = settings.THROTTLE_RATES[scope]
    except (AttributeError, KeyError):
        return None

    identity = _identity(request)
    key = f"throttle:{scope}:{identity}"
    if cache.add(key, 1, timeout=window_seconds):
        count = 1
    else:
        try:
            count = cache.incr(key)
        except ValueError:
            # The window expired between add() and incr(); start a new one.
            cache.set(key, 1, timeout=window_seconds)
            count = 1

    if count <= limit:
        return None

    logger.warning("Throttled %s for %s (%s requests)", scope, identity, count)
    response = HttpResponse(
        message,
        status=429,
        content_type="text/plain; charset=utf-8",
    )
    response["Retry-After"] = str(window_seconds)
    return response
