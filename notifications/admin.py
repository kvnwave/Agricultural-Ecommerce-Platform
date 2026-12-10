from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import Notification, NotificationDelivery


@admin.register(Notification)
class NotificationAdmin(ModelAdmin):
    list_display = ("recipient", "kind", "title", "read_at", "created_at")
    list_filter = ("kind", ("read_at", admin.EmptyFieldListFilter))
    search_fields = ("recipient__email", "recipient__username", "title", "body")
    list_select_related = ("recipient", "actor")
    date_hierarchy = "created_at"
    readonly_fields = (
        "recipient",
        "actor",
        "kind",
        "conversation",
        "listing",
        "saved_search",
        "title",
        "body",
        "url",
        "read_at",
        "created_at",
    )

    def has_add_permission(self, request):
        # Notifications are produced by events, never hand-written.
        return False


@admin.register(NotificationDelivery)
class NotificationDeliveryAdmin(ModelAdmin):
    list_display = (
        "notification",
        "channel",
        "status",
        "attempts",
        "next_attempt_at",
        "created_at",
    )
    list_filter = ("channel", "status")
    search_fields = (
        "notification__recipient__email",
        "notification__title",
        "last_error",
    )
    list_select_related = ("notification__recipient",)
    date_hierarchy = "created_at"
    readonly_fields = (
        "notification",
        "channel",
        "status",
        "dedupe_key",
        "attempts",
        "next_attempt_at",
        "sent_at",
        "last_error",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False
