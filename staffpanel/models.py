"""Records of a pricing concern, kept apart from the listing it is about."""

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class PriceFlag(models.Model):
    """A staff concern about one listing's asking price.

    Every money field is a snapshot of what was on the listing when it was
    flagged: editing the price afterwards must not rewrite the evidence, and
    deleting the listing keeps the history with a title and a null link.
    """

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLEARED = "cleared", "Cleared"
        ACTIONED = "actioned", "Actioned"

    listing = models.ForeignKey(
        "listings.Listing",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="price_flags",
    )
    listing_title = models.CharField(max_length=120)
    farmer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="price_flags",
    )
    category_name = models.CharField(max_length=120)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    unit = models.CharField(max_length=10)
    # The baseline the price was judged against, and how far it sat from it.
    median_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    ratio = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
    )
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.OPEN,
    )
    note = models.TextField(blank=True)
    flagged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="price_flags_raised",
    )
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="price_flags_settled",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["flagged_by", "-created_at"],
                name="flag_actor_created_idx",
            ),
            models.Index(
                fields=["resolved_by", "-resolved_at"],
                name="flag_resolver_created_idx",
            ),
        ]
        constraints = [
            # One live flag per listing: two staff members looking at the same
            # price should land on one queue item, not two.
            models.UniqueConstraint(
                fields=["listing"],
                condition=models.Q(status="open"),
                name="one_open_price_flag_per_listing",
            ),
        ]

    def __str__(self):
        return f"{self.listing_title} ({self.get_status_display()})"

    @property
    def is_open(self):
        return self.status == self.Status.OPEN

    @property
    def direction(self):
        """Whether the asking price sat above or below the median."""

        if self.ratio is None:
            return ""
        if self.ratio > Decimal("1"):
            return "above"
        if self.ratio < Decimal("1"):
            return "below"
        return ""


class Report(models.Model):
    """A complaint or dispute filed against something on the marketplace.

    The subject is snapshotted the way a flag snapshots its price: a listing
    can be edited or deleted, and an account renamed, without the report losing
    what it was about. Only `message` is required; the rest narrows the subject.
    """

    class Kind(models.TextChoices):
        LISTING = "listing", "Listing"
        USER = "user", "Account"
        ORDER = "order", "Deal"
        OTHER = "other", "Something else"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"
        DISMISSED = "dismissed", "Dismissed"

    class Reason(models.TextChoices):
        FRAUD = "fraud", "Fraud or scam"
        PRICING = "pricing", "Manipulated pricing"
        ABUSE = "abuse", "Abusive conduct"
        OTHER = "other", "Something else"

    kind = models.CharField(
        max_length=10,
        choices=Kind.choices,
        default=Kind.OTHER,
    )
    # What the reporter says happened. `other` is the quiet default: only the
    # three named reasons escalate to staff as an alert.
    reason = models.CharField(
        max_length=10,
        choices=Reason.choices,
        default=Reason.OTHER,
    )
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reports_filed",
    )
    listing = models.ForeignKey(
        "listings.Listing",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reports",
    )
    reported_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reports_against",
    )
    order = models.ForeignKey(
        "orders.Order",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reports",
    )
    # What the reporter was looking at, kept even if the row goes away.
    subject_label = models.CharField(max_length=140)
    message = models.TextField()
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.OPEN,
    )
    resolution = models.TextField(blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reports_settled",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    # The account an administrator suspended while handling this report, so the
    # action stays attached to the complaint that produced it.
    suspended_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reports_suspended",
    )
    suspended_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.subject_label} ({self.get_status_display()})"

    @property
    def is_open(self):
        return self.status == self.Status.OPEN


class AuditEntryQuerySet(models.QuerySet):
    def delete(self):
        raise ValidationError("Audit entries are kept forever.")


class AuditEntry(models.Model):
    """One staff action, append-only and kept forever.

    The label and detail are snapshots, so a later rename or deletion never
    changes what the log says happened. Ordinary buyer and farmer activity is
    deliberately not recorded here.
    """

    class Action(models.TextChoices):
        REPORT_RESOLVED = "report_resolved", "Report resolved"
        REPORT_DISMISSED = "report_dismissed", "Report dismissed"
        ACCOUNT_SUSPENDED = "account_suspended", "Account suspended"
        ACCOUNT_RESTORED = "account_restored", "Account restored"
        ROLE_CHANGED = "role_changed", "Role changed"
        STAFF_CREATED = "staff_created", "Staff account created"
        PRICE_FLAGGED = "price_flagged", "Price flagged"
        PRICE_FLAG_CLEARED = "price_flag_cleared", "Price flag cleared"
        PRICE_FLAG_ACTIONED = "price_flag_actioned", "Price flag actioned"
        PRICE_ACCESS_SUSPENDED = (
            "price_access_suspended",
            "Price access suspended",
        )
        PRICE_ACCESS_RESTORED = (
            "price_access_restored",
            "Price access restored",
        )
        OFFICER_GRANTED = "officer_granted", "Market data officer granted"
        OFFICER_REVOKED = "officer_revoked", "Market data officer revoked"
        LOGIN_UNLOCKED = "login_unlocked", "Sign-in lockout cleared"

    objects = AuditEntryQuerySet.as_manager()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_entries",
    )
    action = models.CharField(max_length=32, choices=Action.choices)
    target_label = models.CharField(max_length=200)
    detail = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["actor", "-created_at"],
                name="audit_actor_created_idx",
            ),
            models.Index(
                fields=["action", "-created_at"],
                name="audit_action_created_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Audit entries are append-only; write a new entry instead."
            )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Audit entries are kept forever.")

    def __str__(self):
        return f"{self.actor} {self.get_action_display()}: {self.target_label}"
