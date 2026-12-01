from django.contrib import admin

from .models import PriceFlag


@admin.register(PriceFlag)
class PriceFlagAdmin(admin.ModelAdmin):
    list_display = (
        "listing_title",
        "price",
        "median_price",
        "ratio",
        "status",
        "flagged_by",
        "created_at",
    )
    list_filter = ("status", "created_at")
    search_fields = ("listing_title", "farmer__email", "category_name")
    readonly_fields = ("created_at", "resolved_at")
