from django.conf import settings
from django.db import models


class Notification(models.Model):
    """One in-app event for one recipient.

    The title, preview, and URL are snapshots. An email queued now must still
    read correctly after a display-name change or a deleted listing, so the
    page never has to rebuild the text from related rows that may be gone.
    """

    class Kind(models.TextChoices):
        MESSAGE = "message", "New message"
        OFFER = "offer", "New offer"
        LISTING_EXPIRY = "listing_expiry", "Listing expiring"
        PRICE_CHANGE = "price_change", "Market price changed"
        SAVED_SEARCH = "saved_search", "Saved search match"
        REPORT = "report", "New report"
        OFFER_ACCEPTED = "offer_accepted", "Offer accepted"
        OFFER_DECLINED = "offer_declined", "Offer declined"
        REVIEW_RECEIVED = "review_received", "New review"
        LISTING_RESTOCKED = "listing_restocked", "Back in stock"

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sent_notifications",
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    conversation = models.ForeignKey(
        "chat.Conversation",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="notifications",
    )
    listing = models.ForeignKey(
        "listings.Listing",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="notifications",
    )
    saved_search = models.ForeignKey(
        "listings.SavedSearch",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="notifications",
    )
    # The offer a decision row is about, so the page can accept or decline it
    # straight from the row. SET_NULL: the log keeps the words after the deal
    # row is gone, it only loses the buttons.
    offer = models.ForeignKey(
        "chat.Offer",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="notifications",
    )
    title = models.CharField(max_length=120)
    body = models.CharField(max_length=200, blank=True)
    url = models.CharField(max_length=255)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["recipient", "read_at", "created_at"],
                name="notif_recipient_read_idx",
            ),
        ]
        constraints = [
            # A concurrent publish must not create the same saved-search match
            # twice. Only rows that belong to a saved search are constrained,
            # because ordinary notifications may legitimately repeat a URL.
            models.UniqueConstraint(
                fields=["recipient", "kind", "saved_search", "listing"],
                condition=models.Q(saved_search__isnull=False),
                name="notification_unique_saved_search_match",
            ),
            # A price move is one notice per farmer, commodity and trading day;
            # the URL carries all three.
            models.UniqueConstraint(
                fields=["recipient", "kind", "url"],
                condition=models.Q(kind="price_change"),
                name="notification_unique_price_change",
            ),
        ]

    def __str__(self):
        return f"{self.title} for {self.recipient}"


class NotificationDelivery(models.Model):
    """The email outbox: one row per notification and channel.

    Chat only inserts a pending row. ``send_notification_emails`` drains it, so
    a slow SMTP handshake never delays the WebSocket broadcast.
    """

    class Channel(models.TextChoices):
        EMAIL = "email", "Email"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped"

    notification = models.ForeignKey(
        Notification,
        on_delete=models.CASCADE,
        related_name="deliveries",
    )
    channel = models.CharField(
        max_length=10,
        choices=Channel.choices,
        default=Channel.EMAIL,
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )
    # Correlates deliveries that belong to one conversation, so rapid messages
    # produce one email instead of one per message.
    dedupe_key = models.CharField(max_length=100, blank=True, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["notification", "channel"],
                name="unique_delivery_per_notification_channel",
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "next_attempt_at"],
                name="notif_delivery_due_idx",
            ),
        ]

    def __str__(self):
        return f"{self.channel} {self.status} for notification {self.notification_id}"
