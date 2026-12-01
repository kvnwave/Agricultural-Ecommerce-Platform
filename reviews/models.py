import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Review(models.Model):
    """One side's verdict on one agreed deal.

    A review exists only because an accepted offer exists: the offer is the
    proof that money and produce were meant to change hands. The role is a
    snapshot of how the reviewee was acting in that deal, so a later role
    change never refiles an old review under a different heading.
    """

    class Role(models.TextChoices):
        SELLER = "seller", "Seller"
        BUYER = "buyer", "Buyer"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    offer = models.ForeignKey(
        "chat.Offer",
        on_delete=models.CASCADE,
        related_name="reviews",
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="reviews_written",
    )
    reviewee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="reviews_received",
    )
    # The role the reviewee was in for this deal, not their current role.
    role = models.CharField(max_length=10, choices=Role.choices)
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text="1 is a poor deal, 5 is excellent.",
    )
    body = models.TextField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            # Each side reviews once per deal; a replayed POST changes nothing.
            models.UniqueConstraint(
                fields=["offer", "reviewer"],
                name="review_one_per_offer_reviewer",
            ),
            models.CheckConstraint(
                condition=~models.Q(reviewer=models.F("reviewee")),
                name="review_reviewer_not_reviewee",
            ),
            models.CheckConstraint(
                condition=models.Q(rating__gte=1, rating__lte=5),
                name="review_rating_range",
            ),
        ]
        indexes = [
            models.Index(
                fields=["reviewee", "role", "-created_at"],
                name="review_reviewee_role_idx",
            ),
        ]

    @staticmethod
    def role_for(offer, reviewer):
        """The role the other party was acting in on ``offer``.

        The buyer reviews the seller, so a review the buyer writes files the
        reviewee as a seller, and the farmer's review files the buyer.
        """

        if reviewer.pk == offer.conversation.buyer_id:
            return Review.Role.SELLER
        if reviewer.pk == offer.conversation.farmer_id:
            return Review.Role.BUYER
        # Guessing would file a stranger's review under a real heading.
        raise ValueError("The reviewer is not a party to this offer.")

    def __str__(self):
        return f"{self.reviewer} -> {self.reviewee} ({self.rating}/5)"
