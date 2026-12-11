"""The Django admin login form, sharing the marketplace lockout.

Django's admin uses its own form, not allauth's, so without this wrapper the
five-failure lock is skipped entirely on ``/control-panel/login/``. It also
counted no failures there, which turned the admin login into an unlimited
password-guessing oracle for staff accounts.
"""

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from unfold.forms import AuthenticationForm as UnfoldAuthenticationForm

from . import lockout


class MarketplaceAdminAuthenticationForm(UnfoldAuthenticationForm):
    """Admin login with the same lockout message and counters as allauth.

    The base is the admin theme's form, not Django's directly: it adds the
    widget classes the theme styles, without which the two boxes render with no
    border and no background. It subclasses Django's
    ``AdminAuthenticationForm``, so the staff-only check and the rest stand.
    """

    def _staff_user(self, username):
        if not username:
            return None
        user = (
            get_user_model()
            .objects.filter(email__iexact=username)
            .first()
        )
        if user is None or not user.is_staff:
            return None
        return user

    def clean(self):
        username = (self.data.get("username") or "").strip()
        user = self._staff_user(username)
        if user is not None and user.profile.is_locked:
            # Match the work of an ordinary failed attempt before refusing.
            password = self.data.get("password")
            if password:
                user.check_password(password)
            raise ValidationError(lockout.LOCKED_MESSAGE)
        try:
            cleaned = super().clean()
        except ValidationError:
            # Only a staff account can pass the admin form; counting a buyer
            # here would let an attacker lock an unrelated account through
            # the admin URL.
            if user is not None:
                lockout.register_failure(username)
            raise ValidationError(lockout.LOCKED_MESSAGE)
        if user is not None:
            lockout.clear(self.user_cache)
        return cleaned
