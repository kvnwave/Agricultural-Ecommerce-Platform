from django.urls import path

from . import views

urlpatterns = [
    path("", views.inbox, name="chat"),
    path("start/<uuid:listing_public_id>/", views.chat_start, name="chat_start"),
    path("<uuid:public_id>/", views.chat_thread, name="chat_thread"),
    path("<uuid:public_id>/history/", views.chat_history, name="chat_history"),
    path(
        "<uuid:public_id>/offer-panel/",
        views.chat_offer_panel,
        name="chat_offer_panel",
    ),
    path(
        "<uuid:public_id>/offer/",
        views.chat_offer_create,
        name="chat_offer_create",
    ),
    path(
        "<uuid:public_id>/offer/<uuid:offer_public_id>/respond/",
        views.chat_offer_respond,
        name="chat_offer_respond",
    ),
    path(
        "<uuid:public_id>/offer/<uuid:offer_public_id>/stock/",
        views.chat_offer_stock,
        name="chat_offer_stock",
    ),
]
