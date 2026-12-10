from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import AuditEntry


@admin.register(AuditEntry)
class AuditEntryAdmin(ModelAdmin):
    list_display = ("created_at", "actor_label", "action", "subject_label", "source")
    list_filter = ("action", "source")
    search_fields = ("actor_label", "subject_label")
    readonly_fields = (
        "actor",
        "actor_label",
        "action",
        "subject_label",
        "target",
        "target_listing",
        "source",
        "detail",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
