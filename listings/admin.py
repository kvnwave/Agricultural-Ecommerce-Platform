from django.contrib import admin
from unfold.admin import ModelAdmin, TabularInline

from .models import Category, Listing, ListingImage, ListingLike
from .views import with_likes_total


@admin.register(Category)
class CategoryAdmin(ModelAdmin):
    list_display = ("name", "parent", "slug", "public_id")
    list_filter = ("parent",)
    list_select_related = ("parent",)
    search_fields = ("name", "slug", "public_id")
    prepopulated_fields = {"slug": ("name",)}


class ListingImageInline(TabularInline):
    model = ListingImage
    extra = 0
    # The form and ListingImage.clean enforce the same cap; this is the admin
    # backstop that stops the UI offering more rows than a listing can hold.
    max_num = Listing.MAX_IMAGES
    fields = ("image", "position", "alt_text")


@admin.register(Listing)
class ListingAdmin(ModelAdmin):
    list_display = (
        "title",
        "category",
        "farmer",
        "price",
        "unit",
        "stock_quantity",
        "is_free",
        "status",
        "likes_total",
        "created_at",
    )
    list_filter = ("status", "is_free", "condition", "category", "bulk_order")
    # Description stays out of admin search: an unbounded TextField forces an
    # icontains scan across a join for a field nobody searches by here.
    search_fields = (
        "title",
        "farmer__username",
        "farmer__email",
        "category__name",
    )
    list_select_related = ("farmer", "category")
    raw_id_fields = ("farmer",)
    readonly_fields = (
        "public_id",
        "sold_out_at",
        "created_at",
        "updated_at",
        "likes_total",
    )
    inlines = [ListingImageInline]
    date_hierarchy = "created_at"
    actions = ("mark_sold_out", "mark_active")

    @admin.action(description="Mark selected listings as sold out")
    def mark_sold_out(self, request, queryset):
        updated = queryset.mark_sold_out()
        self.message_user(request, f"{updated} listing(s) marked sold out.")

    @admin.action(description="Relist selected listings as active")
    def mark_active(self, request, queryset):
        updated = queryset.mark_active()
        self.message_user(request, f"{updated} listing(s) marked active.")

    def get_queryset(self, request):
        return with_likes_total(super().get_queryset(request))

    @admin.display(description="Likes", ordering="likes_total")
    def likes_total(self, obj):
        return obj.likes_total


@admin.register(ListingImage)
class ListingImageAdmin(ModelAdmin):
    list_display = ("listing", "position", "alt_text")
    list_select_related = ("listing",)
    search_fields = ("listing__title",)


@admin.register(ListingLike)
class ListingLikeAdmin(ModelAdmin):
    list_display = ("user", "listing", "created_at")
    list_select_related = ("user", "listing")
    search_fields = ("user__email", "listing__title")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
