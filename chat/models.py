import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class Conversation(models.Model):
    """One private thread between a buyer and a listing's farmer."""

    # A buyer gets two declined offers per conversation. A third decline has
    # already been used, so a further offer is refused until the thread ends.
    MAX_DECLINED_OFFERS = 2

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

    def pending_offer(self):
        return self.offers.filter(status=Offer.Status.PENDING).first()

    def accepted_offer(self):
        return self.offers.filter(status=Offer.Status.ACCEPTED).first()

    def declined_offer_count(self):
        return self.offers.filter(status=Offer.Status.DECLINED).count()

    def can_offer(self, user, offers=None):
        """Whether ``user`` may send a new offer on this thread.

        Offers require the listing to still be on the public marketplace, the
        seller to be active, no pending or accepted offer, and at least one
        declined-offer slot left. ``offers`` lets a caller pass an already
        prefetched list so the thread page costs no extra queries.
        """

        # Imported here so chat never loads listings while the app registry is
        # still being built.
        from listings.models import Listing

        if user is None or not user.is_authenticated or user.pk != self.buyer_id:
            return False
        if not self.farmer.is_active:
            return False
        listing = self.listing
        if listing is None or listing.status not in (
            Listing.Status.ACTIVE,
            Listing.Status.SOLD_OUT,
        ):
            return False

        if offers is None:
            offers = list(self.offers.all())
        statuses = [offer.status for offer in offers]
        if Offer.Status.ACCEPTED in statuses or Offer.Status.PENDING in statuses:
            return False
        return statuses.count(Offer.Status.DECLINED) < self.MAX_DECLINED_OFFERS

    def __str__(self):
        return f"{self.listing_title} ({self.buyer} / {self.farmer})"


class ContactEventQuerySet(models.QuerySet):
    """A bulk delete is refused too, not just a row's own ``delete()``."""

    def delete(self):
        raise ValidationError("A logged contact cannot be deleted.")


class ContactEventManager(
    models.Manager.from_queryset(ContactEventQuerySet)
):
    pass


class ContactEvent(models.Model):
    """The inquiry that opened one conversation, kept as evidence.

    The thread is working state: its read marks move, its listing link goes
    ``NULL`` when the farmer deletes the listing, and its messages are the
    conversation itself. This row is the record the SRS asks for — buyer,
    farmer, listing and the time the buyer first made contact — so a later
    dispute can still read who approached whom, about what, and when.
    """

    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="contacts_made",
    )
    farmer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="contacts_received",
    )
    conversation = models.ForeignKey(
        Conversation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="contact_events",
    )
    listing = models.ForeignKey(
        "listings.Listing",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="contact_events",
    )
    # The listing's own id, because ``listing`` goes NULL when it is deleted.
    listing_public_id = models.UUIDField()
    listing_title = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ContactEventManager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["buyer", "-created_at"],
                name="contact_buyer_created_idx",
            ),
            models.Index(
                fields=["farmer", "-created_at"],
                name="contact_farmer_created_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        """Only ever insert: the inquiry is the record of what happened."""

        if not self._state.adding:
            raise ValidationError("A logged contact cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """Refuse: either party's inquiry is permanent audit evidence."""

        raise ValidationError("A logged contact cannot be deleted.")

    def __str__(self):
        return f"{self.buyer} contacted {self.farmer} about {self.listing_title}"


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


class Offer(models.Model):
    """A buyer's per-unit price proposal inside one conversation.

    Rows are the durable negotiation log. A pending offer is either accepted
    (finalizing the agreed price for the thread) or declined, which keeps the
    conversation open and lets the buyer try again until the decline cap.
    Decided rows are never edited again.
    """

    # An offer more than 30% below the asking price is flagged as unusually
    # low for the seller, because a lowball is a common fraud opener. The
    # floor is the share of the asking price an acceptable offer must reach.
    LOW_OFFER_RATIO = Decimal("0.70")

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="offers",
    )
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="offers_made",
    )
    unit_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    # Snapshot of the listing unit ("kg") so the log reads after a deletion.
    unit = models.CharField(max_length=10)
    # How much the buyer wants at that price. Rows stored before the field
    # existed keep price-only display; a deal needs a quantity to be a total.
    quantity = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    # Snapshot of the price the buyer countered: keeps the low-offer caution
    # meaningful after the farmer edits or deletes the listing. None is a free
    # listing and is never flagged.
    listing_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="offers_decided",
    )

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(unit_price__gte=Decimal("0.01")),
                name="chat_offer_price_positive",
            ),
            # Two offers must never wait on the same seller at once; the buyer
            # waits for the current one to be decided.
            models.UniqueConstraint(
                fields=["conversation"],
                condition=models.Q(status="pending"),
                name="chat_one_pending_offer_per_conversation",
            ),
            # A stored quantity is always a positive amount; legacy rows keep
            # NULL rather than a fabricated number.
            models.CheckConstraint(
                condition=(
                    models.Q(quantity__isnull=True)
                    | models.Q(quantity__gte=Decimal("0.01"))
                ),
                name="chat_offer_quantity_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=["conversation", "-created_at"],
                name="chat_offer_conv_created_idx",
            ),
        ]

    @property
    def price_percent(self):
        """Whole percent of the asking price, or None when there is none."""

        if self.listing_price is None or self.listing_price <= 0:
            return None
        ratio = self.unit_price / self.listing_price * 100
        return int(ratio.quantize(Decimal("1")))

    @property
    def is_low_offer(self):
        if self.listing_price is None:
            return False
        return self.unit_price < self.listing_price * self.LOW_OFFER_RATIO

    @property
    def total(self):
        """What the whole amount costs, or None when no quantity was named."""

        if self.quantity is None:
            return None
        return (self.unit_price * self.quantity).quantize(Decimal("0.01"))

    @property
    def exceeds_stock(self):
        """True when the buyer asked for more than the listing publishes."""

        listing = self.conversation.listing
        if listing is None or self.quantity is None:
            return False
        return self.quantity > listing.stock_quantity

    @property
    def quantity_text(self):
        """Quantity without trailing zeros, for chat messages and notices."""

        if self.quantity is None:
            return ""
        return f"{self.quantity.normalize():f}"

    def __str__(self):
        return f"{self.quantity_text} {self.unit} at {self.unit_price} ({self.status})"
