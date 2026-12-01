from django.urls import path

from . import views

urlpatterns = [
    path("sales/", views.sales, name="farmer_sales"),
]
