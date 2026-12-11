from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import ContactEvent, Conversation, Message, Offer


@admin.register(Conversation)
class ConversationAdmin(ModelAdmin):
    list_display = ("listing_title", "buyer", "farmer", "last_message_at")
    list_select_related = ("buyer", "farmer")
    search_fields = ("listing_title", "buyer__email", "farmer__email")
    readonly_fields = tuple(field.name for field in Conversation._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    # Audit evidence: a contact transcript must not be deletable by anyone,
    # including staff. Account closure anonymizes the row rather than deleting
    # it, so nothing legitimate needs this.
    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ContactEvent)
class ContactEventAdmin(ModelAdmin):
    """The inquiry log: buyer, farmer, listing and when it was opened."""

    list_display = (
        "listing_title",
        "buyer",
        "farmer",
        "created_at",
    )
    list_select_related = ("buyer", "farmer", "listing")
    search_fields = (
        "listing_title",
        "buyer__email",
        "farmer__email",
    )
    readonly_fields = tuple(field.name for field in ContactEvent._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Offer)
class OfferAdmin(ModelAdmin):
    """The read-only negotiation log, including each finalized price."""

    list_display = (
        "conversation",
        "unit_price",
        "quantity",
        "unit",
        "listing_price",
        "status",
        "buyer",
        "created_at",
        "decided_at",
    )
    list_filter = ("status",)
    list_select_related = ("conversation", "buyer", "decided_by")
    search_fields = (
        "conversation__listing_title",
        "buyer__email",
        "conversation__farmer__email",
    )
    readonly_fields = tuple(field.name for field in Offer._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Message)
class MessageAdmin(ModelAdmin):
    list_display = ("conversation", "sender", "created_at")
    list_select_related = ("conversation", "sender")
    search_fields = ("body", "sender__email")
    readonly_fields = tuple(field.name for field in Message._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
