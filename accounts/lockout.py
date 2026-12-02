"""Sign-in lockout after repeated failed attempts.

The SRS asks for 5 failures, a 15-minute lock, and three ways out: the lock
times out, the person resets their password, or staff unlock it. The counters
live on the profile so a staff page can clear them, and the lock itself is
enforced by every sign-in entry point (the allauth form, the Django admin form,
and social login) before a password is checked.
"""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

MAX_FAILED_ATTEMPTS = settings.LOGIN_LOCKOUT_ATTEMPTS
LOCKOUT_MINUTES = settings.LOGIN_LOCKOUT_COOLDOWN_MINUTES
# One message for every failed attempt, whether the address exists, is locked,
# or the password is merely wrong. A different message for a locked account
# would tell an attacker which addresses are real and which are locked.
LOCKED_MESSAGE = (
    "The email address and/or password you specified are not correct. "
    f"Too many failed sign-ins can lock an account for {LOCKOUT_MINUTES} "
    "minutes; the lock times out, reset your password, or ask staff to "
    "unlock it."
)


def _locked_profile(user):
    """Lock the profile row while its counters change, or return ``None``."""

    # Imported here so importing this module never forces the accounts app to
    # load before Django has finished building the app registry.
    from .models import Profile

    try:
        return Profile.objects.select_for_update().get(
            pk=user.profile.pk
        )
    except Profile.DoesNotExist:
        return None


def register_failure(email):
    """Count one failed attempt for the account with this email, if any."""

    email = (email or "").strip()
    if not email:
        return None
    with transaction.atomic():
        user = (
            get_user_model()
            .objects.filter(email__iexact=email)
            .first()
        )
        if user is None:
            return None
        profile = _locked_profile(user)
        if profile is None:
            return None
        now = timezone.now()
        # A lock that has run out starts a fresh window; otherwise the count
        # would still be at the limit and one new failure would lock again.
        if profile.locked_until and profile.locked_until <= now:
            profile.failed_login_count = 0
            profile.locked_until = None
        if profile.is_locked:
            return profile
        profile.failed_login_count += 1
        fields = ["failed_login_count", "updated_at"]
        if profile.failed_login_count >= MAX_FAILED_ATTEMPTS:
            profile.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            fields.append("locked_until")
        profile.save(update_fields=fields)
        return profile


def clear_provider_throttle(user, request=None):
    """Drop allauth's per-email failed sign-in counter for this account.

    The profile counters drive the marketplace lock, but allauth also counts
    failed sign-ins per email under its own ``login_failed`` rate. A staff
    unlock that resets only the profile leaves that counter at the limit, so
    the correct password is still refused until the throttle expires. Only the
    per-email rate is cleared: the per-IP rate counts every account behind one
    address and must survive.
    """

    from django.core.cache import cache

    from allauth.account.adapter import get_adapter
    from allauth.core.internal import ratelimit

    # The staff page passes its request so the key matches the one the
    # sign-in attempt built (same site, same address); the password-reset
    # path has no request and falls back to the configured site.
    login_key = get_adapter()._get_login_attempts_cache_key(
        request, email=user.email
    )
    for rate in ratelimit.get_rates(
        app="allauth.account", action="login_failed"
    ):
        if rate.per != "key":
            continue
        cache_key = ratelimit.get_cache_key(
            request,
            app="allauth.account",
            action="login_failed",
            rate=rate,
            key=login_key,
        )
        with ratelimit.cache_lock(cache_key) as locked:
            if locked:
                cache.delete(cache_key)


def clear(user):
    """Remove the lock and its counters after a reset or a staff unlock."""

    with transaction.atomic():
        profile = _locked_profile(user)
        if profile is None:
            return
        if not profile.failed_login_count and not profile.locked_until:
            return
        profile.failed_login_count = 0
        profile.locked_until = None
        profile.save(
            update_fields=["failed_login_count", "locked_until", "updated_at"]
        )
