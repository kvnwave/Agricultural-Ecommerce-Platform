from django.urls import path

from . import views

urlpatterns = [
    path("monitor/", views.monitor, name="staff_monitor"),
    path("prices/", views.prices, name="staff_prices"),
    path("flags/", views.flags, name="staff_flags"),
    path("analytics/", views.analytics, name="staff_analytics"),
    path("audit/", views.audit_log, name="staff_audit"),
    path("users/", views.users, name="staff_users"),
    path("users/create/", views.user_create, name="staff_user_create"),
    path(
        "users/<int:user_id>/status/",
        views.user_status,
        name="staff_user_status",
    ),
    path(
        "users/<int:user_id>/report/",
        views.user_report,
        name="staff_user_report",
    ),
    path(
        "users/<int:user_id>/unlock/",
        views.user_unlock,
        name="staff_user_unlock",
    ),
    path(
        "users/<int:user_id>/role/",
        views.user_role,
        name="staff_user_role",
    ),
    path(
        "users/<int:user_id>/pricing/",
        views.user_pricing,
        name="staff_user_pricing",
    ),
    path("reports/", views.reports, name="staff_reports"),
    path(
        "reports/per-admin/",
        views.admin_commodity_report,
        name="staff_admin_report",
    ),
    path(
        "reports/<int:report_id>/resolve/",
        views.report_resolve,
        name="staff_report_resolve",
    ),
    path(
        "reports/<int:report_id>/",
        views.report_detail,
        name="staff_report_detail",
    ),
    path(
        "reports/<int:report_id>/suspend/",
        views.report_suspend,
        name="staff_report_suspend",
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
