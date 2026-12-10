from django.urls import path

from . import views

urlpatterns = [
    path("", views.notifications_view, name="notifications"),
    path(
        "read/",
        views.notifications_mark_all_read,
        name="notifications_mark_all_read",
    ),
    path("<int:pk>/open/", views.notifications_open, name="notifications_open"),
]
