from django.urls import path

from . import views

urlpatterns = [
    path("", views.buyer_orders, name="buyer_orders"),
    path("sales/", views.sales, name="farmer_sales"),
]
