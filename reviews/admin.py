from django.contrib import admin

from .models import Review


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    """Reviews are written through the marketplace, never by hand."""

    list_display = ("reviewee", "role", "rating", "reviewer", "created_at")
    list_filter = ("role", "rating")
    search_fields = ("reviewer__username", "reviewee__username", "body")
    list_select_related = ("reviewer", "reviewee")
    readonly_fields = (
        "public_id",
        "offer",
        "reviewer",
        "reviewee",
        "role",
        "rating",
        "body",
        "created_at",
    )

    def has_add_permission(self, request):
        return False
