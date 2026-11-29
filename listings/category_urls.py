from django.urls import path

from . import views

urlpatterns = [
    path("", views.category_index, name="category_index"),
    # The public ID resolves the page; the slug is checked by the view, which
    # redirects a wrong or missing slug to the canonical URL.
    path(
        "<str:public_id>/",
        views.category_detail,
        name="category_detail_bare",
    ),
    path(
        "<str:public_id>/<slug:slug>/",
        views.category_detail,
        name="category_detail",
    ),
]
