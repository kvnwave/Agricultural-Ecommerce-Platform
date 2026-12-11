from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import PriceFlag, Report


@admin.register(PriceFlag)
class PriceFlagAdmin(ModelAdmin):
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


@admin.register(Report)
class ReportAdmin(ModelAdmin):
    list_display = (
        "subject_label",
        "kind",
        "reporter",
        "status",
        "created_at",
    )
    list_filter = ("kind", "status", "created_at")
    search_fields = ("subject_label", "message", "reporter__email")
    readonly_fields = ("created_at", "resolved_at")
