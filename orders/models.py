"""The deal an accepted offer produced."""

import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class Order(models.Model):
    """One agreed deal, recorded when the farmer accepts an offer.

    A farmer's sales, a buyer's history and any later report read this row
    instead of rebuilding totals from the negotiation. Every money field is a
    snapshot: editing or deleting the listing must never restate what was
    agreed, and the listing title is copied for the same reason.
    """

    # A deal nobody reviewed goes semi-completed once this much time passes.
    # The state is derived on read, so no scheduled job is needed and a late
    # review still moves the deal to completed.
    SEMI_COMPLETED_AFTER = timedelta(days=7)

    class Status(models.TextChoices):
        AGREED = "agreed", "Agreed"
        COMPLETED = "completed", "Completed"
        SEMI_COMPLETED = "semi_completed", "Semi-completed"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    offer = models.OneToOneField(
        "chat.Offer",
        on_delete=models.PROTECT,
        related_name="order",
    )
    conversation = models.ForeignKey(
        "chat.Conversation",
        on_delete=models.PROTECT,
        related_name="orders",
    )
    # Nullable so deleting a listing keeps the deal it produced.
    listing = models.ForeignKey(
        "listings.Listing",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="orders",
    )
    listing_title = models.CharField(max_length=120)
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders_made",
    )
    farmer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders_received",
    )
    quantity = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    unit = models.CharField(max_length=10)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gte=Decimal("0.01")),
                name="order_quantity_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(total__gte=Decimal("0.00")),
                name="order_total_not_negative",
            ),
        ]
        indexes = [
            # The farmer's sales list and the buyer's history both page
            # newest first, one side each.
            models.Index(
                fields=["farmer", "-created_at"],
                name="order_farmer_created_idx",
            ),
            models.Index(
                fields=["buyer", "-created_at"],
                name="order_buyer_created_idx",
            ),
        ]

    @classmethod
    def record(cls, offer):
        """Record the deal for an accepted offer, or return the existing row.

        Offers stored before the quantity field existed cannot become a deal
        with an amount, so they record nothing rather than a guessed figure;
        the acceptance itself still stands.
        """

        if offer.quantity is None:
            return None

        conversation = offer.conversation
        listing = conversation.listing
        title = conversation.listing_title or (listing.title if listing else "")
        order, _ = cls.objects.get_or_create(
            offer=offer,
            defaults={
                "conversation": conversation,
                "listing": listing,
                "listing_title": title[:120],
                "buyer": offer.buyer,
                "farmer": conversation.farmer,
                "quantity": offer.quantity,
                "unit": offer.unit,
                "unit_price": offer.unit_price,
                "total": (offer.unit_price * offer.quantity).quantize(
                    Decimal("0.01")
                ),
            },
        )
        return order

    @property
    def reviewed_by(self):
        """The user ids that already reviewed this deal."""

        return set(self.offer.reviews.values_list("reviewer_id", flat=True))

    @property
    def is_completed(self):
        """Both sides reviewed: the buyer and the farmer each filed one.

        The sales page annotates ``reviews_count`` so a page of deals costs one
        query; a single order falls back to reading its reviews.
        """

        counted = getattr(self, "reviews_count", None)
        if counted is not None:
            return counted >= 2
        return {self.buyer_id, self.farmer_id} <= self.reviewed_by

    @property
    def status_label(self):
        """The human label for the derived status, for badges and admin."""

        return self.Status(self.status).label

    @property
    def status(self):
        """Completed, semi-completed or still merely agreed.

        Business rule: a deal is completed once both sides reviewed; a deal
        accepted with no review and no action for seven days is
        semi-completed. Reviews always win over the clock, so a late review
        still completes a semi-completed row.
        """

        if self.is_completed:
            return self.Status.COMPLETED
        if timezone.now() - self.created_at >= self.SEMI_COMPLETED_AFTER:
            return self.Status.SEMI_COMPLETED
        return self.Status.AGREED

    def __str__(self):
        return f"{self.quantity} {self.unit} of {self.listing_title}"
