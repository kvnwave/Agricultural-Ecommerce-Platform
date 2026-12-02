from django.contrib import admin

from .models import ReferencePrice


@admin.register(ReferencePrice)
class ReferencePriceAdmin(admin.ModelAdmin):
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
