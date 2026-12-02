"""Market prices worked out from the marketplace, kept apart from listings."""

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from listings.models import Category, Listing


class ReferencePriceQuerySet(models.QuerySet):
    """Bulk deletes are refused too, not just a row's own ``delete()``."""

    def delete(self):
        raise ValidationError("A stored reference price cannot be deleted.")


class ReferencePriceManager(
    models.Manager.from_queryset(ReferencePriceQuerySet)
):
    pass


class ReferencePrice(models.Model):
    """The marketplace's own price for one commodity on one trading day.

    A row is a snapshot of the asking prices that were on the market that day:
    the median with the middle half as its range, taken over a short window of
    active paid listings. The daily command writes one row per commodity, so a
    past day is never rewritten and the history is permanent.
    """

    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="reference_prices",
    )
    # The unit is part of the commodity: a median that mixed ₱/kg with
    # ₱/piece would describe neither price.
    unit = models.CharField(max_length=10, choices=Listing.Unit.choices)
    trading_date = models.DateField()
    # How many asking prices the row was measured from; below MIN_SAMPLE no
    # row is written at all.
    sample_size = models.PositiveIntegerField()
    median = models.DecimalField(max_digits=10, decimal_places=2)
    low = models.DecimalField(max_digits=10, decimal_places=2)
    high = models.DecimalField(max_digits=10, decimal_places=2)
    computed_at = models.DateTimeField(auto_now_add=True)

    objects = ReferencePriceManager()

    class Meta:
        ordering = ["-trading_date", "category__name", "unit"]
        constraints = [
            # One row per commodity per day: running the snapshot twice must
            # not queue a second price for the same day.
            models.UniqueConstraint(
                fields=["category", "unit", "trading_date"],
                name="pricing_one_reference_per_commodity_day",
            ),
            models.CheckConstraint(
                condition=models.Q(sample_size__gte=1),
                name="pricing_reference_sample_positive",
            ),
            # The median always sits inside the range it was measured with.
            models.CheckConstraint(
                condition=models.Q(
                    low__lte=models.F("median"),
                    median__lte=models.F("high"),
                ),
                name="pricing_reference_range_order",
            ),
        ]

    def save(self, *args, **kwargs):
        """Only ever insert: a stored day is the record of that market."""

        if not self._state.adding:
            raise ValidationError(
                "A stored reference price cannot be changed; write a newer "
                "trading day instead."
            )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """Refuse: the history is permanent, so nothing may remove a day."""

        raise ValidationError("A stored reference price cannot be deleted.")

    def __str__(self):
        return f"{self.category} / {self.unit} on {self.trading_date}"

    @property
    def is_outdated(self):
        """Whether the row is no longer today's trading day."""

        return self.trading_date < timezone.localdate()
