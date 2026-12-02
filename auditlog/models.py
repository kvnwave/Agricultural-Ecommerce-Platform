"""The immutable log of staff actions.

Each row names the account that acted, its label at that moment, the action,
the subject's label, and the panels it came from. A later rename or account
deletion changes nothing: the labels are snapshots and the actor link is set
to null rather than cascading. Nothing in code or the admin may edit, delete
or bulk-delete a row.
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class AuditEntryQuerySet(models.QuerySet):
    """Bulk mutations are refused too, not just a row's own methods."""

    def delete(self):
        raise ValidationError("Audit entries are kept forever.")

    def update(self, **kwargs):
        raise ValidationError(
            "Audit entries are append-only; write a new entry instead."
        )

    def bulk_update(self, objs, fields, **kwargs):
        raise ValidationError(
            "Audit entries are append-only; write a new entry instead."
        )


class AuditEntry(models.Model):
    """One staff action, append-only and kept forever.

    The labels are snapshots, so a later rename or deletion never changes
    what the log says happened. Ordinary buyer and farmer activity is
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
        ACCOUNT_UNLOCKED = "account_unlocked", "Account unlocked"
        FARMER_REPORT_GENERATED = (
            "farmer_report_generated",
            "Farmer report generated",
        )

    objects = AuditEntryQuerySet.as_manager()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_entries",
    )
    # The actor's public name at the moment of the action, so deleting the
    # account never leaves an anonymous row.
    actor_label = models.CharField(max_length=100, blank=True)
    action = models.CharField(max_length=32, choices=Action.choices)
    subject_label = models.CharField(max_length=200)
    target = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_targets",
    )
    target_listing = models.ForeignKey(
        "listings.Listing",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_targets",
    )
    # The panel page the action came from, so a row can be traced back.
    source = models.CharField(max_length=40, blank=True)
    detail = models.TextField(blank=True)
    # Defaulted rather than auto_now_add so a test or an import can record an
    # older entry; the save/update guards still make every later write fail.
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["actor", "-created_at"],
                name="auditlog_actor_created_idx",
            ),
            models.Index(
                fields=["action", "-created_at"],
                name="auditlog_action_created_idx",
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
        return f"{self.actor} {self.get_action_display()}: {self.subject_label}"
