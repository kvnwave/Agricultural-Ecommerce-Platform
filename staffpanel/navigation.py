"""Sidebar badges, capability checks and the environment label for the admin.

Unfold calls these by dotted path from ``UNFOLD``, so each one takes the
request and returns a plain value.
"""

from django.conf import settings

from config.permissions import (
    MANAGE_MARKET_DATA,
    MODERATE_LISTINGS,
    has_capability,
)

from .models import PriceFlag, Report


def can_moderate(request):
    """Whether this account may settle a flag, a report, or a role."""

    return has_capability(request.user, MODERATE_LISTINGS)


def can_manage_market_data(request):
    """Whether this account may read the market data pages."""

    return has_capability(request.user, MANAGE_MARKET_DATA)


def open_report_badge(request):
    """The number on the Complaints item, or nothing when it is zero."""

    if not can_moderate(request):
        return ""
    return Report.objects.filter(status=Report.Status.OPEN).count() or ""


def open_flag_badge(request):
    """The number on the Price flags item, or nothing when it is zero."""

    if not can_moderate(request):
        return ""
    return PriceFlag.objects.filter(status=PriceFlag.Status.OPEN).count() or ""


def environment_callback(request):
    """The label in the top-right corner: a local run says so."""

    if settings.DEBUG:
        return ["Local", "warning"]
    return ["Production", "success"]
