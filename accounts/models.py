import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower
from django.utils.functional import cached_property


def avatar_upload_path(instance, filename):
    """Unique per-user names prevent one upload from replacing another."""

    return f"avatars/{instance.user_id}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"


class User(AbstractUser):
    """Django admin and permissions assume a username; allauth logs in by email."""

    email = models.EmailField(unique=True)
    # None means the user has never changed their handle, so the first change
    # is immediate and the cooldown starts after it.
    username_changed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("username"),
                name="accounts_user_username_ci_unique",
            ),
            # Postgres compares email case-sensitively. Without this, admin
            # creation or createsuperuser can add A@x.com beside a@x.com and
            # split one person's account.
            models.UniqueConstraint(
                Lower("email"),
                name="accounts_user_email_ci_unique",
            ),
        ]

    @property
    def public_name(self):
        """Name shown to other users, without the reverse ``profile.user`` query.

        ``select_related("farmer__profile")`` loads the profile but not the
        profile's back-reference to this user. Reading the name from the user
        keeps card rendering free of an N+1 query.
        """

        profile = getattr(self, "profile", None)
        display_name = (profile.display_name if profile else "").strip()
        return display_name or self.get_full_name().strip() or "Farmer"


class UsernameHistory(models.Model):
    """Audit trail for support: who held which handle, and when."""

    class Reason(models.TextChoices):
        USER = "user", "User"
        ADMIN = "admin", "Admin"
        MIGRATION = "migration", "Migration"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="username_history",
    )
    old_username = models.CharField(max_length=150, db_index=True)
    new_username = models.CharField(max_length=150)
    changed_at = models.DateTimeField(auto_now_add=True, db_index=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="username_changes_made",
    )
    reason = models.CharField(
        max_length=10,
        choices=Reason.choices,
        default=Reason.USER,
    )

    class Meta:
        ordering = ["-changed_at"]
        verbose_name_plural = "username history"

    def __str__(self):
        return f"{self.old_username} -> {self.new_username}"


class Profile(models.Model):
    """Marketplace data kept out of User so auth changes do not affect it."""

    class Role(models.TextChoices):
        FARMER = "farmer", "Farmer"
        BUYER = "buyer", "Buyer"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    # Signup collects only email/password, so new accounts start as buyers.
    role = models.CharField(
        max_length=10,
        choices=Role.choices,
        default=Role.BUYER,
    )
    # Public-facing name. Usernames are internal handles, so the marketplace
    # never falls back to one: an empty display name renders as "Farmer".
    display_name = models.CharField(
        max_length=80,
        blank=True,
        help_text="Shown on your listings. Leave empty to show “Farmer”.",
    )
    phone = models.CharField(max_length=32, blank=True)
    location = models.CharField(max_length=255, blank=True)
    email_notifications = models.BooleanField(default=True)
    # SMS is opt-in because each send has a cost.
    sms_notifications = models.BooleanField(default=False)
    avatar = models.ImageField(
        upload_to=avatar_upload_path,
        blank=True,
        help_text="Shown instead of your Google photo.",
    )
    show_google_avatar = models.BooleanField(
        default=False,
        help_text="Show your Google profile photo when you have not uploaded one.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def public_name(self):
        """Name shown to other marketplace users, never the internal handle."""

        return (
            (self.display_name or "").strip()
            or self.user.get_full_name().strip()
            or "Farmer"
        )

    @cached_property
    def avatar_url(self):
        """An uploaded photo wins; otherwise use Google's only when opted in.

        Templates read this more than once per render. Caching the lookup
        prevents a second social-account query on the same page.
        """

        if self.avatar:
            return self.avatar.url

        if not self.show_google_avatar:
            return ""

        account = self.user.socialaccount_set.filter(provider="google").first()
        if not account:
            return ""
        # A linked account can outlive its provider credentials (for example
        # after rotating the Google app). get_avatar_url() raises in that case;
        # an avatar is optional, so fall back to the initial instead.
        try:
            return account.get_avatar_url() or ""
        except Exception:
            return ""

    def __str__(self):
        return f"{self.user.get_username()} ({self.get_role_display()})"
