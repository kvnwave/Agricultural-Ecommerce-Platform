from django.urls import path

from . import views

urlpatterns = [
    path(
        "<uuid:offer_public_id>/new/",
        views.review_create,
        name="review_create",
    ),
]
