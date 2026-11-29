"""Liveness endpoint for the host's deployment and uptime checks.

It deliberately queries nothing: a health check that touches the database (or
the media bucket) reports the dependency's outage as a dead process and makes
the platform restart a worker that is serving fine. The app-wide request cap
exempts this path in ``config.ratelimit`` so polling cannot exhaust a limit or
be refused during an incident.
"""

from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


@never_cache
@require_GET
def health_check(request):
    return HttpResponse("ok", content_type="text/plain; charset=utf-8")
