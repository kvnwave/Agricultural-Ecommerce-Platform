from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import ExternalPrice, ReferencePrice


@admin.register(ReferencePrice)
class ReferencePriceAdmin(ModelAdmin):
    """Read-only: the daily command is the only writer of these rows."""

    list_display = (
        "category",
        "unit",
        "trading_date",
        "sample_size",
        "median",
        "low",
        "high",
        "computed_at",
    )
    list_filter = ("unit", "trading_date")
    search_fields = ("category__name",)

    # A reference price is evidence of what the market asked, so nobody — not
    # even a superuser — edits or deletes one by hand.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ExternalPrice)
class ExternalPriceAdmin(ModelAdmin):
    """Read-only: a corrected file is re-imported, not edited by hand."""

    list_display = (
        "source",
        "category",
        "unit",
        "price_date",
        "price",
        "imported_at",
    )
    list_filter = ("source", "unit", "price_date")
    search_fields = ("source", "category__name")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
