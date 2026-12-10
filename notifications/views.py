from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext
from django.views.decorators.http import require_GET, require_POST

from .models import Notification

NOTIFICATIONS_PER_PAGE = 24

# The strip above the log. ``None`` means every kind, so a staff member's
# report rows stay reachable without a tab of their own.
TABS = (
    ("all", "All", None),
    ("offers", "Offers", (Notification.Kind.OFFER,)),
    ("messages", "Messages", (Notification.Kind.MESSAGE,)),
    (
        "deals",
        "Deals",
        (Notification.Kind.OFFER_ACCEPTED, Notification.Kind.OFFER_DECLINED),
    ),
    ("reviews", "Reviews", (Notification.Kind.REVIEW_RECEIVED,)),
    (
        "market",
        "Market",
        (
            Notification.Kind.PRICE_CHANGE,
            Notification.Kind.SAVED_SEARCH,
            Notification.Kind.LISTING_RESTOCKED,
            Notification.Kind.LISTING_EXPIRY,
        ),
    ),
)
TAB_KINDS = {key: kinds for key, _, kinds in TABS}


def clean_tab(value):
    """An unknown or missing tab reads as All, never as an error."""

    return value if value in TAB_KINDS else "all"


def tab_urls():
    """One fixed address per tab, built from the constants in `TABS`.

    The addresses are made here, never from the caller's text. A redirect
    that comes back to this page picks one of them by key, so a posted or
    linked tab name can not become part of a redirect target. That is what
    keeps the view clear of CodeQL's untrusted-redirection rule, and it is
    also the rule's own advice: name the allowed targets, choose one.
    """

    base = reverse("notifications")
    return {
        key: (base if key == "all" else f"{base}?tab={key}") for key in TAB_KINDS
    }


def notifications_url(tab):
    return tab_urls()[clean_tab(tab)]


def day_groups(notifications):
    """Split one page into Today, Yesterday and dated groups.

    The label is built here rather than in the template so the page never
    needs a filter chain to decide which heading a row belongs under.
    """

    today = timezone.localdate()
    groups = []
    for item in notifications:
        day = timezone.localtime(item.created_at).date()
        if day == today:
            label = gettext("Today")
        elif day == today - timedelta(days=1):
            label = gettext("Yesterday")
        else:
            label = date_format(day, "M j, Y")
        if not groups or groups[-1]["key"] != day:
            groups.append({"key": day, "label": label, "items": []})
        groups[-1]["items"].append(item)
    return groups


@login_required
@require_GET
def notifications_view(request):
    tab = clean_tab(request.GET.get("tab"))
    kinds = TAB_KINDS[tab]

    queryset = Notification.objects.filter(
        recipient=request.user,
    ).select_related("actor__profile", "offer", "conversation")
    if kinds:
        queryset = queryset.filter(kind__in=kinds)

    page_obj = Paginator(queryset, NOTIFICATIONS_PER_PAGE).get_page(
        request.GET.get("page")
    )
    notifications = list(page_obj)

    # One grouped count answers both the badge total and every tab: the page
    # never runs a count per tab.
    unread_by_kind = {
        row["kind"]: row["total"]
        for row in Notification.objects.filter(
            recipient=request.user,
            read_at__isnull=True,
        )
        .values("kind")
        .annotate(total=Count("id"))
    }
    unread_total = sum(unread_by_kind.values())
    tabs = [
        {
            "key": key,
            "label": gettext(label),
            "count": (
                unread_total
                if tab_kinds is None
                else sum(unread_by_kind.get(kind, 0) for kind in tab_kinds)
            ),
            "active": key == tab,
            "url": notifications_url(key),
        }
        for key, label, tab_kinds in TABS
    ]

    return render(
        request,
        "notifications/notifications.html",
        {
            "page_obj": page_obj,
            "notifications": notifications,
            "day_groups": day_groups(notifications),
            "tabs": tabs,
            "tab": tab,
            "unread_total": unread_total,
        },
    )


@login_required
@require_GET
def notifications_open(request, pk):
    """Acknowledge one row, then go where it points.

    The page no longer marks rows read when it loads, so this is the click
    that says "seen". The stored URL is a path this app wrote; the host check
    keeps a corrupted row from becoming an open redirect.
    """

    notification = get_object_or_404(
        Notification, pk=pk, recipient=request.user
    )
    if notification.read_at is None:
        Notification.objects.filter(
            pk=notification.pk, read_at__isnull=True
        ).update(read_at=timezone.now())

    target = notification.url
    if not url_has_allowed_host_and_scheme(
        target,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect("notifications")
    return redirect(target)


@login_required
@require_POST
def notifications_mark_all_read(request):
    Notification.objects.filter(
        recipient=request.user, read_at__isnull=True
    ).update(read_at=timezone.now())
    messages.success(request, "All notifications are marked as read.")
    return redirect(notifications_url(request.POST.get("tab")))
