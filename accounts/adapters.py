"""allauth hooks that apply the marketplace username policy."""

import logging

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.core import context as allauth_context
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect

from . import lockout, usernames

logger = logging.getLogger("accounts.mail")

# Shown when an account mail cannot be handed to the mail server. The account
# itself is already saved, so the page must not turn a mail outage into a 500.
MAIL_FAILURE_MESSAGE = (
    "We could not send that email just now. Please try again in a moment. "
    "If it keeps failing, contact support."
)


class AccountAdapter(DefaultAccountAdapter):
    """Normalize and validate usernames for email and social signup."""

    def send_mail(self, template_prefix, email, context):
        """Never let a delivery failure abort the flow that triggered it.

        Production mail leaves over SMTP, and a host that blocks outbound SMTP
        (Render's free tier does) turns every send into a timeout. allauth
        calls this while saving a signup or a password reset, so an unhandled
        error here surfaced as a 500 after the account row was already
        written. Log the failure, keep the account, and tell the person the
        mail did not go out.
        """

        try:
            return super().send_mail(template_prefix, email, context)
        except Exception:
            logger.exception(
                "Account email %s to %s could not be sent", template_prefix, email
            )
            # allauth reads the request from its own context, not from the
            # template context passed here, so look there first.
            request = getattr(allauth_context, "request", None) or context.get(
                "request"
            )
            if request is not None:
                messages.warning(request, MAIL_FAILURE_MESSAGE)
            return 0

    def clean_username(self, username, shallow=False):
        username = usernames.validate_username(username)
        # Keep allauth's configured validators and blacklist in the loop, but
        # skip its exact-match query; the case-insensitive check follows.
        username = super().clean_username(username, shallow=True)
        if not shallow and usernames.username_exists(username):
            raise ValidationError(
                "That username is already taken.",
                code="username_taken",
            )
        return username

    def generate_unique_username(self, txts, regex=None):
        """Ignore name/email-derived candidates and use a neutral handle."""

        return usernames.generate_username()


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    """Do not carry provider names or email addresses into the username."""

    def pre_social_login(self, request, sociallogin):
        """Refuse a locked account before allauth signs it in.

        Social login never goes through ``LoginForm``, so without this check
        a locked account could still enter with its linked Google account.
        """

        super().pre_social_login(request, sociallogin)
        user = sociallogin.user
        if user is None or not user.pk:
            return
        profile = getattr(user, "profile", None)
        if profile is not None and profile.is_locked:
            raise ImmediateHttpResponse(redirect("account_login"))

    def get_signup_form_initial_data(self, sociallogin):
        initial = super().get_signup_form_initial_data(sociallogin)
        initial["username"] = ""
        return initial

    def authenticate_by_email(self, sociallogin):
        """Match a local account only when that address is already verified.

        allauth's ``prefer_verified`` flag sorts verified addresses first but
        falls back to unverified ones. Without this guard, anyone could
        pre-register a victim's address and inherit their later Google login.
        """

        result = super().authenticate_by_email(sociallogin)
        if not result:
            return None
        user, email = result
        if not EmailAddress.objects.filter(
            user=user,
            email__iexact=email,
            verified=True,
        ).exists():
            return None
        return result
