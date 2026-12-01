from django.urls import path

from . import views

urlpatterns = [
    path("monitor/", views.monitor, name="staff_monitor"),
    path("flags/", views.flags, name="staff_flags"),
    path("reports/", views.reports, name="staff_reports"),
    path(
        "reports/<int:report_id>/resolve/",
        views.report_resolve,
        name="staff_report_resolve",
    ),
    path(
        "flags/<int:flag_id>/resolve/",
        views.flag_resolve,
        name="staff_flag_resolve",
    ),
    path(
        "listings/<uuid:public_id>/flag/",
        views.flag_price,
        name="staff_flag_price",
    ),
]
