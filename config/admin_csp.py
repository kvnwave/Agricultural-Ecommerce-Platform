"""Loosen the Content Security Policy for the admin path, and only that path.

Unfold draws its sidebar and command search with Alpine.js, whose evaluator
needs ``'unsafe-eval'``, and it sets inline styles, which need
``'unsafe-inline'`` for styles. Upstream declined a nonce-based build
(django-unfold#1535), so the policy is relaxed for the staff admin alone: one
path, behind the staff sign-in, behind the mandatory second factor, and listed
as staff-only at the proxy.

Everything else keeps ``SECURE_CSP`` exactly as it is, and the admin keeps the
report URI, so a violation there still reaches ``/csp-report/``.
"""

from django.conf import settings
from django.utils.csp import CSP, build_policy


def admin_policy():
    """The public policy, with the two Unfold needs and nothing else added."""

    policy = dict(settings.SECURE_CSP)
    policy["script-src"] = [CSP.SELF, CSP.UNSAFE_EVAL, CSP.UNSAFE_INLINE]
    policy["style-src"] = [CSP.SELF, CSP.UNSAFE_INLINE]
    # Material Symbols ships with Unfold as a font file; "data:" covers the
    # inline face it may fall back to.
    policy["font-src"] = [CSP.SELF, "data:"]
    return build_policy(policy)


class AdminCSPMiddleware:
    """Replace the policy header for a request under the admin path.

    This middleware must sit *before* Django's CSP middleware in ``MIDDLEWARE``:
    responses run in reverse order, so the admin policy is written last and
    wins for the admin only.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self.prefix = f"/{settings.DJANGO_ADMIN_PATH}"
        self.policy = admin_policy()

    def __call__(self, request):
        response = self.get_response(request)
        if request.path_info.startswith(self.prefix):
            response.headers["Content-Security-Policy"] = self.policy
        return response
