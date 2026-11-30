from decimal import Decimal

from django import forms


class OfferForm(forms.Form):
    """The buyer's per-unit price proposal."""

    unit_price = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        label="Your price",
    )
