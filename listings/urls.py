from django.urls import path

from . import views

urlpatterns = [
    path("", views.listings_view, name="listings"),
    path(
        "suggest/",
        views.listing_suggestions,
        name="listing_suggestions",
    ),
    path(
        "locations/",
        views.location_suggestions,
        name="location_suggestions",
    ),
    path(
        "markets/",
        views.nearby_markets,
        name="nearby_markets",
    ),
    path("mine/", views.my_listings, name="my_listings"),
    path(
        "saved-searches/",
        views.saved_searches,
        name="saved_searches",
    ),
    path(
        "saved-searches/new/",
        views.saved_search_create,
        name="saved_search_create",
    ),
    path(
        "saved-searches/<int:pk>/delete/",
        views.saved_search_delete,
        name="saved_search_delete",
    ),
    path("liked/", views.liked_listings, name="liked_listings"),
    path("new/", views.listing_create, name="listing_create"),
    path(
        "<uuid:public_id>/",
        views.listing_detail,
        name="listing_detail",
    ),
    path(
        "<uuid:public_id>/like/",
        views.listing_like_toggle,
        name="listing_like_toggle",
    ),
    path(
        "<uuid:public_id>/status/",
        views.listing_status,
        name="listing_status",
    ),
    path(
        "<uuid:public_id>/edit/",
        views.listing_update,
        name="listing_update",
    ),
    path(
        "<uuid:public_id>/delete/",
        views.listing_delete,
        name="listing_delete",
    ),
]
