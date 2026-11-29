"""Small cache-backed throttle for actions allauth does not rate limit."""

import hashlib

from django.conf import settings
from django.core.cache import cache


def allow(scope, identity, *, limit, window):
    """Count one hit for ``identity`` in ``scope`` and report whether it is allowed.

    Uses the shared database cache, so the limit holds across workers. Keys are
    hashed to keep arbitrary identities out of the cache key syntax.
    """

    if not getattr(settings, "MARKETPLACE_RATE_LIMITS_ENABLED", True):
        return True

    digest = hashlib.sha256(str(identity).encode("utf-8")).hexdigest()
    key = f"throttle:{scope}:{digest}"
    try:
        count = cache.incr(key)
    except ValueError:
        cache.add(key, 1, window)
        count = cache.get(key, 1)
        # A concurrent request may have created the key between add and get.
        if count == 1:
            return True
    return count <= limit
