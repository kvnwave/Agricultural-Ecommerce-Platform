import uuid

from django.conf import settings
from django.db import models


class Conversation(models.Model):
    """One private thread between a buyer and a listing's farmer."""

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    # SET_NULL: deleting a listing must not erase the buyer's message history.
    listing = models.ForeignKey(
        "listings.Listing",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="conversations",
    )
    listing_title = models.CharField(max_length=120)
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="buyer_conversations",
    )
    # Denormalized so participant checks never depend on a possibly-NULL listing.
    farmer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="farmer_conversations",
    )
    buyer_last_read_at = models.DateTimeField(null=True, blank=True)
    farmer_last_read_at = models.DateTimeField(null=True, blank=True)
    last_message_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["listing", "buyer"],
                name="unique_conversation_per_listing_buyer",
            ),
            models.CheckConstraint(
                condition=~models.Q(buyer=models.F("farmer")),
                name="chat_buyer_not_farmer",
            ),
        ]

    def is_participant(self, user):
        return user.is_authenticated and user.pk in (self.buyer_id, self.farmer_id)

    def other_party(self, user):
        return self.farmer if user.pk == self.buyer_id else self.buyer

    def read_field_for(self, user):
        """Name of the timestamp column that belongs to this participant."""
        return "buyer_last_read_at" if user.pk == self.buyer_id else "farmer_last_read_at"

    def __str__(self):
        return f"{self.listing_title} ({self.buyer} / {self.farmer})"


class Message(models.Model):
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_messages",
    )
    # max_length is not enforced on TextField at the DB level; the consumer enforces it.
    body = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["conversation", "id"], name="chat_msg_conv_id_idx")]

    def __str__(self):
        return f"{self.sender} in {self.conversation_id}: {self.body[:30]}"
