from django.contrib import admin

from .models import AuditEntry, PriceFlag, Report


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


@admin.register(AuditEntry)
class AuditEntryAdmin(admin.ModelAdmin):
    """Read-only: the log is written by staff actions, never by hand."""

    list_display = ("actor", "action", "target_label", "created_at")
    list_filter = ("action", "created_at")
    search_fields = ("actor__email", "target_label", "detail")
    readonly_fields = (
        "actor",
        "action",
        "target_label",
        "detail",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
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
