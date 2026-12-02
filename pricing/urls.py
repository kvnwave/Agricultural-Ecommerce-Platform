from django.urls import path

from . import views

urlpatterns = [
    path("lookup/", views.reference_lookup, name="reference_lookup"),
    path("history/", views.reference_history, name="reference_history"),
]
