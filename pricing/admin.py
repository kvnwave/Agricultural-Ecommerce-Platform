from django.contrib import admin

from .models import ReferencePrice


@admin.register(ReferencePrice)
class ReferencePriceAdmin(admin.ModelAdmin):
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
