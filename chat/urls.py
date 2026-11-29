from django.urls import path

from . import views

urlpatterns = [
    path("", views.inbox, name="chat"),
    path("start/<uuid:listing_public_id>/", views.chat_start, name="chat_start"),
    path("<uuid:public_id>/", views.chat_thread, name="chat_thread"),
    path("<uuid:public_id>/history/", views.chat_history, name="chat_history"),
]
