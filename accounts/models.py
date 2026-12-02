import uuid
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.functional import cached_property


def avatar_upload_path(instance, filename):
    """Unique per-user names prevent one upload from replacing another."""

    return f"avatars/{instance.user_id}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"


def cover_upload_path(instance, filename):
    """The profile banner, stored beside the avatar of the same user."""

    return f"covers/{instance.user_id}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"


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
            # Email is the login identifier, so Postgres must agree with the
            # form that "A@x.com" and "a@x.com" are the same account.
            models.UniqueConstraint(
                Lower("email"),
                name="accounts_user_email_ci_unique",
            ),
        ]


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
        # Reads the market data and moderates nothing: no listing may be made
        # or messaged from this role. The stored value is 7 characters, which
        # fits the field's 10, and signup never offers it.
        MARKET_OFFICER = "officer", "Market data officer"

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
    # Public, editable label shown on listings. The username stays internal
    # because allauth derives it from the email local part.
    display_name = models.CharField(
        max_length=60,
        blank=True,
        help_text="Shown on your listings instead of your username.",
    )
    phone = models.CharField(max_length=32, blank=True)
    # The visitor's chosen interface language. Saved when they use the header
    # switcher, and used to render their queued notification emails.
    language = models.CharField(
        max_length=8,
        choices=settings.LANGUAGES,
        default="en",
    )
    location = models.CharField(max_length=255, blank=True)
    # Filled from the first published listing's location; the owner can
    # correct it, and a later listing never overwrites it.
    barangay = models.CharField(max_length=120, blank=True)
    # Farmer-only: the marketplace side of the profile.
    farm_name = models.CharField(max_length=90, blank=True)
    farm_size = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Hectares.",
    )
    # Buyer-only: the public market they normally buy from.
    preferred_market = models.ForeignKey(
        "listings.PublicMarket",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    # Set when the owner closes the account, so the staff panel can tell that
    # apart from a suspension. The actor is recorded rather than inferred, and
    # both survive a panel action.
    deactivated_at = models.DateTimeField(null=True, blank=True)
    deactivated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="deactivations_performed",
    )
    # A deleted account keeps its row so the deal record survives, so this is
    # what stops the person being named by it.
    deleted_at = models.DateTimeField(null=True, blank=True)
    # An investigation may take the market-price pages away from an account
    # without closing it or removing its role: the SRS suspends the entry
    # privilege, not the person. Set by a super-administrator only.
    pricing_suspended_at = models.DateTimeField(null=True, blank=True)
    pricing_suspended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pricing_suspensions_performed",
    )
    pricing_suspension_note = models.CharField(max_length=200, blank=True)
    # Repeated failed sign-ins lock the account for 15 minutes (see
    # accounts.lockout). The timeout, a password reset, or staff clear both.
    failed_login_count = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    email_notifications = models.BooleanField(default=True)
    # SMS is opt-in because each send has a cost.
    sms_notifications = models.BooleanField(default=False)
    avatar = models.ImageField(
        upload_to=avatar_upload_path,
        blank=True,
        help_text="Shown instead of your Google photo.",
    )
    cover = models.ImageField(
        upload_to=cover_upload_path,
        blank=True,
        help_text="Banner image behind your profile photo.",
    )
    show_google_avatar = models.BooleanField(
        default=False,
        help_text="Show your Google profile photo when you have not uploaded one.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def set_role(self, role):
        """The one writer of the role field.

        ``role`` is a single column, so an account can never hold two at once;
        what needs guarding is the value. A role outside the choices would be
        stored happily by the database and then match no page, so it is
        refused here instead, and only this column is written.
        """

        if role not in type(self).Role.values:
            raise ValueError(f"Unknown role {role!r}.")
        self.role = role
        self.save(update_fields=["role"])

    @property
    def is_locked(self):
        return self.locked_until is not None and self.locked_until > timezone.now()

    @property
    def public_name(self):
        """Name shown to other users, never the internal username.

        An explicit display name wins. The fallback is a neutral role label so
        a listing never leaks the email-derived handle.
        """

        if self.deleted_at:
            return "Deleted account"
        name = (self.display_name or "").strip()
        if name:
            return name
        return f"{self.get_role_display()} #{self.user_id}"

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

        try:
            account = self.user.socialaccount_set.filter(provider="google").first()
            return (account.get_avatar_url() or "") if account else ""
        except Exception:
            # A linked account stored without usable credentials or extra data
            # must not break a page that only wants an avatar.
            return ""

    def __str__(self):
        return f"{self.user.get_username()} ({self.get_role_display()})"


class Follow(models.Model):
    """A visitor's standing interest in one farmer.

    Not a subscription: it only tells the browse feed to show this farmer's
    listings before everyone else's. The pair is unique, so the toggle can
    never create a second row.
    """

    follower = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="following",
    )
    farmer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="followers",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["follower", "farmer"],
                name="unique_follow",
            ),
            models.CheckConstraint(
                condition=~models.Q(follower=models.F("farmer")),
                name="follow_not_self",
            ),
        ]
        indexes = [
            models.Index(
                fields=["farmer", "-created_at"],
                name="follow_farmer_created_idx",
            ),
        ]

    def __str__(self):
        return f"{self.follower} follows {self.farmer}"
