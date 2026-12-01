from decimal import Decimal

from django import forms


class OfferForm(forms.Form):
    """The buyer's proposal: how much they want, at what price per unit."""

    unit_price = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        label="Your price",
    )
    quantity = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        label="Quantity",
    )
