"""App-wide request cap: defense in depth behind the edge proxy.

The edge (Cloudflare or nginx) should reject floods before they reach Django,
but that configuration lives outside this repository. This middleware applies a
coarse per-identity ceiling to every request the app serves, so a missing or
misconfigured edge rule is not the only thing between a client and unbounded
requests.

Identity is the signed-in account, or the socket address for anonymous
visitors. ``X-Forwarded-For`` is read only when ``TRUST_X_FORWARDED_PROTO``
says a proxy has vetted the connection, because until then a client can pick a
new identity per request by sending its own header. The last hop is used: a
trusted proxy appends the address it saw, so every earlier entry is still
client-controlled.

The cap sits above the per-action throttles in ``config.throttling`` so an
account that lives inside its action limits never meets it (the highest action
limit is 300 searches a minute; the authenticated cap is 600). Signed-in
visitors are keyed by account rather than address, so a shared office or mobile
carrier NAT cannot lock everyone out because one account is busy.

When the shared cache is unavailable the middleware degrades instead of failing
open or raising: it counts in a bounded process-local table, logs at ERROR, and
keeps serving. Each worker then enforces its own share of the cap, so the
aggregate ceiling during an outage is (cap x workers). Requests are still
bounded and are never turned into a 500.
"""

import hashlib
import threading
import time

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse
from django.urls import reverse

from config.throttling import client_address, security_logger

# Bound on the in-process fallback table, so a cache outage cannot make it
# unbounded. Reaching it evicts the entries closest to expiry.
FALLBACK_MAX_ENTRIES = 4096

_fallback_lock = threading.Lock()
_fallback_counts = {}

_exempt_prefixes = None


def _is_exempt(path):
    """True for paths a deployment check or asset request must always reach."""

    global _exempt_prefixes
    if _exempt_prefixes is None:
        _exempt_prefixes = (
            settings.STATIC_URL,
            settings.MEDIA_URL,
            reverse("health_check"),
        )
    return path.startswith(_exempt_prefixes)


def _identity(request):
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return f"user:{user.pk}"
    return f"ip:{client_address(request)}"


def _limit(request):
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return settings.REQUEST_RATE_LIMIT_USER
    return settings.REQUEST_RATE_LIMIT_ANONYMOUS


def _now():
    """Current time in seconds; a seam the tests can pin."""

    return time.time()


def _cache_key(identity, window):
    """Key the counter by identity and window.

    The window start is part of the key because ``DatabaseCache.incr`` re-saves
    the row with the backend's default timeout: a plain TTL turned the 60
    second window into a five minute rolling block, so a client that waited the
    advertised ``Retry-After`` was still refused. A fresh window now starts a
    fresh row no matter how long the old one lingers.
    """

    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    window_start = int(_now()) // window
    return f"request-cap:{digest}:{window_start}"


def _count_shared(key, window):
    """Increment this window's counter in the shared cache.

    Same ``add`` then ``incr`` order as ``config.throttling.allow``: every
    request increments exactly once, and two simultaneous first requests cannot
    both read the initial value and slip under a limit of one.
    """

    cache.add(key, 0, window)
    try:
        return cache.incr(key)
    except ValueError:
        # The key expired between add and incr. Start the window again.
        cache.add(key, 0, window)
        return cache.incr(key)


def _count_local(key, window):
    """Count in this process only, for when the shared cache is down."""

    now = time.monotonic()
    with _fallback_lock:
        if len(_fallback_counts) >= FALLBACK_MAX_ENTRIES:
            stale = sorted(
                _fallback_counts,
                key=lambda existing: _fallback_counts[existing][1],
            )
            for expired in stale[: len(stale) // 2]:
                del _fallback_counts[expired]

        count, expires_at = _fallback_counts.get(key, (0, now + window))
        if expires_at <= now:
            count, expires_at = 0, now + window
        count += 1
        _fallback_counts[key] = (count, expires_at)
    return count


class RequestRateLimitMiddleware:
    """Answer a request past the app-wide cap with a clean 429.

    The response is plain text on purpose: rendering a template here would run
    context processors and the session for a request that is being refused.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if self._applies(request):
            identity = _identity(request)
            limit, window = _limit(request)
            key = _cache_key(identity, window)
            try:
                count = _count_shared(key, window)
            except Exception:
                # Degrade, do not disable and do not raise: a cache outage
                # must not turn ordinary traffic into 500s or leave the app
                # with no cap at all. Counting per process keeps this worker
                # bounded until the shared cache returns.
                security_logger.error(
                    "request cap cache unavailable; counting in-process"
                )
                count = _count_local(key, window)

            if count > limit:
                security_logger.warning(
                    "request cap denied path=%s identity=%s limit=%s window=%s",
                    request.path_info,
                    identity,
                    limit,
                    window,
                )
                response = HttpResponse(
                    "Too many requests. Please slow down and try again.",
                    status=429,
                    content_type="text/plain; charset=utf-8",
                )
                response["Retry-After"] = str(window)
                return response

        return self.get_response(request)

    @staticmethod
    def _applies(request):
        if not getattr(settings, "MARKETPLACE_RATE_LIMITS_ENABLED", True):
            return False
        return not _is_exempt(request.path_info)
