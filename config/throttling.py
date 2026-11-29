"""Small cache-backed throttle for actions allauth does not rate limit."""

import hashlib
import logging

from django.conf import settings
from django.core.cache import cache

# Security events have their own logger so a log drain can alert on abuse
# without sifting through application output. See LOGGING in settings.py.
security_logger = logging.getLogger("security")


def allow(scope, identity, *, limit, window):
    """Count one hit for ``identity`` in ``scope`` and report whether it is allowed.

    Uses the shared database cache, so the limit holds across workers. Keys are
    hashed to keep arbitrary identities out of the cache key syntax.
    """

    if not getattr(settings, "MARKETPLACE_RATE_LIMITS_ENABLED", True):
        return True

    digest = hashlib.sha256(str(identity).encode("utf-8")).hexdigest()
    key = f"throttle:{scope}:{digest}"
    # ``add`` only creates a missing (or expired) key, then ``incr`` counts
    # this request. Every request increments exactly once; the older
    # incr-then-add-then-read path could let two simultaneous first requests
    # both read the initial value and pass a limit of one.
    cache.add(key, 0, window)
    try:
        count = cache.incr(key)
    except ValueError:
        # The key expired between add and incr. Start the window again.
        cache.add(key, 0, window)
        try:
            count = cache.incr(key)
        except ValueError:
            # Another worker expired it again. Failing open keeps a cache
            # hiccup from turning a page action into a 500.
            return True

    if count > limit:
        # The identity is a user number or the socket address, never a
        # credential, so it is safe to record and useful when tracing abuse.
        security_logger.warning(
            "throttle denied scope=%s identity=%s limit=%s window=%s",
            scope,
            identity,
            limit,
            window,
        )
        return False
    return True
