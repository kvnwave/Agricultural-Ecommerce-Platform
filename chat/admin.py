from django.contrib import admin

from .models import Conversation, Message


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("listing_title", "buyer", "farmer", "last_message_at")
    list_select_related = ("buyer", "farmer")
    search_fields = ("listing_title", "buyer__email", "farmer__email")
    readonly_fields = tuple(field.name for field in Conversation._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("conversation", "sender", "created_at")
    list_select_related = ("conversation", "sender")
    search_fields = ("body", "sender__email")
    readonly_fields = tuple(field.name for field in Message._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
