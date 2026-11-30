import json
import logging

from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

logger = logging.getLogger(__name__)

MAX_CSP_REPORT_BYTES = 16 * 1024


@csrf_exempt
@require_POST
def csp_report_view(request):
    """Receive browser CSP violation reports and log a bounded summary."""

    raw_body = request.body[:MAX_CSP_REPORT_BYTES].decode(
        "utf-8", errors="replace"
    )
    if raw_body:
        try:
            payload = json.loads(raw_body)
        except ValueError:
            payload = raw_body
        # ``%r``, not ``%s``: the body is caller-controlled, and a raw
        # newline in a JSON string would otherwise let a report forge extra
        # lines in the log.
        logger.warning("CSP violation report: %r", payload)
    return HttpResponse(status=204)
