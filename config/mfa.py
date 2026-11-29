"""Require a second factor for staff accounts.

``allauth.mfa`` handles enrollment but offers no "this user must enroll"
setting, so this middleware redirects a signed-in staff member without an
authenticator to the activation page. Buyers and farmers are untouched;
two-factor authentication stays optional for them.

The activation flow, the password reauthentication it asks for, and logout are
exempt: redirecting those would trap the staff member in a loop with no way to
sign out or finish enrolling.
"""

from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse
from allauth.mfa.utils import is_mfa_enabled

_exempt_prefixes = None


def _is_exempt(path):
    """True for the pages an unenrolled staff member must still reach."""

    global _exempt_prefixes
    if _exempt_prefixes is None:
        _exempt_prefixes = (
            # Every allauth.mfa route, including its reauthentication step.
            reverse("mfa_index"),
            # The password fallback the enrollment view redirects to when the
            # session is too old to add an authenticator.
            reverse("account_reauthenticate"),
            reverse("account_logout"),
            settings.STATIC_URL,
        )
    return path.startswith(_exempt_prefixes)


class StaffMFARequiredMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if self._needs_enrollment(request):
            messages.info(
                request,
                "Staff accounts must set up two-factor authentication.",
            )
            return redirect("mfa_activate_totp")
        return self.get_response(request)

    @staticmethod
    def _needs_enrollment(request):
        if not getattr(settings, "STAFF_MFA_REQUIRED", True):
            return False

        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated or not user.is_staff:
            return False
        if _is_exempt(request.path_info):
            return False
        return not is_mfa_enabled(user)
