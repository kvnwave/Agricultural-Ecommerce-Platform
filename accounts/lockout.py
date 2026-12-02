"""Sign-in lockout after repeated failed attempts.

The SRS asks for 5 failures, a 15-minute lock, and three ways out: the lock
times out, the person resets their password, or staff unlock it. The counters
live on the profile so a staff page can clear them, and the lock itself is
enforced when the sign-in form validates, before allauth checks a password.
"""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

MAX_FAILED_ATTEMPTS = settings.LOGIN_LOCKOUT_ATTEMPTS
LOCKOUT_MINUTES = settings.LOGIN_LOCKOUT_COOLDOWN_MINUTES
LOCKED_MESSAGE = (
    f"Too many failed sign-ins. Try again in {LOCKOUT_MINUTES} minutes, "
    "reset your password, or ask staff to unlock your account."
)


def register_failure(email):
    """Count one failed attempt for the account with this email, if any."""

    user = (
        get_user_model()
        .objects.filter(email__iexact=email.strip())
        .first()
    )
    if user is None:
        return None
    profile = user.profile
    if profile.is_locked:
        return profile
    profile.failed_login_count += 1
    fields = ["failed_login_count", "updated_at"]
    if profile.failed_login_count >= MAX_FAILED_ATTEMPTS:
        profile.locked_until = timezone.now() + timedelta(
            minutes=LOCKOUT_MINUTES
        )
        fields.append("locked_until")
    profile.save(update_fields=fields)
    return profile


def clear(user):
    """Remove the lock and its counters after a reset or a staff unlock."""

    profile = user.profile
    if not profile.failed_login_count and not profile.locked_until:
        return
    profile.failed_login_count = 0
    profile.locked_until = None
    profile.save(
        update_fields=["failed_login_count", "locked_until", "updated_at"]
    )
