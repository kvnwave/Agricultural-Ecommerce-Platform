"""Channel layer selection for the chat WebSockets.

Redis is only needed when more than one process serves sockets. A single
process works with the in-memory layer, so the choice here is about deployment
shape, not about chat itself.
"""

import logging
import socket
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

IN_MEMORY_BACKEND = "channels.layers.InMemoryChannelLayer"
REDIS_BACKEND = "channels_redis.core.RedisChannelLayer"
DEFAULT_REDIS_PORT = 6379
# A local Redis answers in microseconds; this only needs to cover "nothing is
# listening", so a short timeout keeps startup fast on a misconfigured host.
PROBE_TIMEOUT_SECONDS = 0.5


def redis_reachable(url):
    """Whether a TCP connection to the URL's host and port succeeds."""

    parsed = urlparse(url)
    if not parsed.hostname:
        return False
    try:
        with socket.create_connection(
            (parsed.hostname, parsed.port or DEFAULT_REDIS_PORT),
            timeout=PROBE_TIMEOUT_SECONDS,
        ):
            return True
    except OSError:
        return False


def channel_layer_settings(redis_url, *, debug):
    """Build ``CHANNEL_LAYERS`` for the configured Redis URL.

    In development an unreachable Redis falls back to the in-memory layer with
    a warning: a stale ``REDIS_URL`` copied from an older ``.env`` must not turn
    every chat handshake into a 500 on a machine that never installed Redis.

    Production keeps the Redis configuration even when the probe fails. A
    silent in-memory fallback there would accept messages on one worker and
    drop them for every other worker, which is worse than a visible error.
    """

    url = (redis_url or "").strip()
    if not url:
        return {"default": {"BACKEND": IN_MEMORY_BACKEND}}

    if debug and not redis_reachable(url):
        parsed = urlparse(url)
        # Host and port only: a Redis URL may carry a password.
        location = f"{parsed.hostname}:{parsed.port or DEFAULT_REDIS_PORT}"
        logger.warning(
            "REDIS_URL points at %s, which is unreachable. Using the in-memory "
            "channel layer for development. Clear REDIS_URL or start Redis.",
            location,
        )
        return {"default": {"BACKEND": IN_MEMORY_BACKEND}}

    return {
        "default": {
            "BACKEND": REDIS_BACKEND,
            "CONFIG": {
                "hosts": [url],
                "capacity": 1000,
                "expiry": 10,
                "prefix": "agri",
            },
        }
    }
