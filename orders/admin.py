from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import Order


@admin.register(Order)
class OrderAdmin(ModelAdmin):
    """The deal log is read-only: it is the record of what was agreed."""

    list_display = (
        "listing_title",
        "farmer",
        "buyer",
        "quantity",
        "unit",
        "unit_price",
        "total",
        "status",
        "created_at",
    )
    list_filter = ("unit", "created_at")
    list_select_related = ("farmer", "buyer", "listing")
    search_fields = (
        "listing_title",
        "buyer__email",
        "farmer__email",
    )
    readonly_fields = tuple(field.name for field in Order._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
