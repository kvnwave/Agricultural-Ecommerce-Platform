"""The staff dashboard: the work that is waiting, and the detail of one item.

Unfold renders ``templates/admin/index.html`` and fills its context from
``dashboard_callback``. Nothing here writes: every button posts to the queue
views in ``staffpanel.views``, so the capability checks and the audit log stay
in one place.

The page is built in a fixed number of queries. The queue counts come from the
lists themselves unless a list is full, and the detail adds one or two queries
for the related rows only.
"""

from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.urls import reverse
from django.utils import timezone
from django.utils.timesince import timesince

from config.permissions import (
    MANAGE_MARKET_DATA,
    MODERATE_LISTINGS,
    has_capability,
)
from listings.models import Listing
from orders.models import Order
from pricing.services import latest_reference

from .models import PriceFlag, Report

QUEUE_SIZE = 20

# The only value a queue action accepts for "send me back to the dashboard".
# A path or a URL is refused: the return trip is a name, not a redirect target.
DASHBOARD_RETURN = "dashboard"

FILTERS = (
    ("all", "All"),
    ("flags", "Price flags"),
    ("reports", "Complaints"),
)

OPEN_LISTING_STATES = (Listing.Status.ACTIVE, Listing.Status.SOLD_OUT)


def dashboard_callback(request, context):
    """Fill the admin index with the queue and the selected item."""

    moderate = has_capability(request.user, MODERATE_LISTINGS)
    market = has_capability(request.user, MANAGE_MARKET_DATA)

    flags, reports = _queue() if moderate else ([], [])
    open_flags = len(flags)
    if len(flags) == QUEUE_SIZE:
        open_flags = PriceFlag.objects.filter(
            status=PriceFlag.Status.OPEN
        ).count()
    open_reports = len(reports)
    if len(reports) == QUEUE_SIZE:
        open_reports = Report.objects.filter(
            status=Report.Status.OPEN
        ).count()

    chosen = (request.GET.get("kind") or "all").strip()
    if chosen not in {key for key, _ in FILTERS}:
        chosen = "all"

    counts = {
        "all": open_flags + open_reports,
        "flags": open_flags,
        "reports": open_reports,
    }
    items = _items(flags, reports, chosen)
    selected = _selected(request, items)

    context.update(
        {
            "panel": {
                "moderate": moderate,
                "market": market,
                "summary": _summary(open_flags, open_reports),
                "filters": [
                    {
                        "key": key,
                        "label": label,
                        "count": counts[key],
                        "url": "?kind=%s" % key,
                        "active": key == chosen,
                    }
                    for key, label in FILTERS
                ],
                "items": [
                    {
                        **item,
                        "url": _link(item, chosen),
                        "selected": selected is not None
                        and item["key"] == selected["key"],
                    }
                    for item in items
                ],
                "detail": _detail(selected),
                "totals": _totals(),
                "queue_empty": not items,
            }
        }
    )
    return context


def _queue():
    """The open flags and the open complaints, newest first, capped."""

    flags = list(
        PriceFlag.objects.filter(status=PriceFlag.Status.OPEN)
        .select_related(
            "listing__category",
            "farmer__profile",
            "flagged_by__profile",
        )
        .order_by("-created_at", "-id")[:QUEUE_SIZE]
    )
    reports = list(
        Report.objects.filter(status=Report.Status.OPEN)
        .select_related(
            "reporter__profile",
            "reported_user__profile",
            "listing",
        )
        .order_by("-created_at", "-id")[:QUEUE_SIZE]
    )
    return flags, reports


def _items(flags, reports, chosen):
    items = []
    if chosen in ("all", "flags"):
        items.extend(_flag_item(flag) for flag in flags)
    if chosen in ("all", "reports"):
        items.extend(_report_item(report) for report in reports)
    items.sort(key=lambda item: item["created_at"], reverse=True)
    return items


def _flag_item(flag):
    return {
        "key": "flag-%s" % flag.pk,
        "kind": "flag",
        "kind_label": "Price flag",
        "title": flag.listing_title,
        "subtitle": "%s · ₱%s / %s"
        % (flag.category_name, f"{flag.price:,.2f}", flag.unit),
        "created_at": flag.created_at,
        "record": flag,
    }


def _report_item(report):
    return {
        "key": "report-%s" % report.pk,
        "kind": "report",
        "kind_label": "Complaint",
        "title": report.subject_label,
        "subtitle": "%s · %s"
        % (report.get_kind_display(), report.get_reason_display()),
        "created_at": report.created_at,
        "record": report,
    }


def _link(item, chosen):
    query = "?open=%s" % item["key"]
    if chosen != "all":
        query += "&kind=%s" % chosen
    return query


def _selected(request, items):
    """The item named by ``?open=``, or the first one in the list."""

    wanted = (request.GET.get("open") or "").strip()
    for item in items:
        if item["key"] == wanted:
            return item
    return items[0] if items else None


def _detail(item):
    if item is None:
        return None
    if item["kind"] == "flag":
        return _flag_detail(item["record"])
    return _report_detail(item["record"])


def _flag_detail(flag):
    listing = flag.listing
    reference = None
    if listing is not None and listing.category_id:
        reference = latest_reference(listing.category, flag.unit)

    tiles = [
        {
            "label": "Asking price",
            "value": "₱%s" % f"{flag.price:,.2f}",
            "note": "per %s" % flag.unit,
        },
        {
            "label": "Category median",
            "value": _money(flag.median_price),
            "note": flag.category_name,
        },
        {
            "label": "Ratio",
            "value": "%s×" % f"{flag.ratio:.2f}" if flag.ratio is not None else "—",
            "note": flag.direction or "no median",
        },
        {
            "label": "Reference sample",
            "value": str(reference.sample_size) if reference else "—",
            "note": "snapshot of %s" % reference.trading_date.strftime("%b %d, %Y")
            if reference
            else "no snapshot yet",
        },
    ]

    bars = []
    if reference is not None:
        rows = (
            ("This price", flag.price, "flag"),
            ("Low", reference.low, "base"),
            ("Median", reference.median, "base"),
            ("High", reference.high, "base"),
        )
        top = max((value for _, value, _ in rows), default=Decimal("0"))
        if top > 0:
            bars = [
                {
                    "label": label,
                    "value": "₱%s" % f"{value:,.2f}",
                    "width": max(2, round(float(value / top) * 100)),
                    "tone": tone,
                }
                for label, value, tone in rows
            ]

    checks = [
        "Asked ₱%s per %s for %s."
        % (f"{flag.price:,.2f}", flag.unit, flag.category_name)
    ]
    if flag.median_price is not None and flag.ratio is not None:
        checks.append(
            "The category median was ₱%s, so this price is %.2f× it."
            % (f"{flag.median_price:,.2f}", flag.ratio)
        )
    if reference is not None:
        checks.append(
            "The newest snapshot counted %s paid listings on %s."
            % (
                reference.sample_size,
                reference.trading_date.strftime("%b %d, %Y"),
            )
        )
    else:
        checks.append(
            "No reference snapshot covers this commodity and unit yet, so the "
            "flag carries only its own median."
        )
    checks.append(
        "Flagged by %s on %s."
        % (
            _name(flag.flagged_by),
            timezone.localtime(flag.created_at).strftime("%b %d, %Y"),
        )
    )

    related = []
    if flag.farmer_id:
        related = [
            {
                "title": row.title,
                "subtitle": "%s · %s"
                % (
                    row.get_status_display(),
                    "Free"
                    if row.is_free
                    else "₱%s / %s" % (f"{row.price:,.2f}", row.unit),
                ),
                "url": reverse("listing_detail", args=[row.public_id]),
            }
            for row in Listing.objects.filter(
                farmer_id=flag.farmer_id, status__in=OPEN_LISTING_STATES
            )
            .order_by("-created_at", "-id")[:4]
        ]

    links = []
    if listing is not None:
        links.append(
            {
                "label": "Open listing",
                "url": reverse("listing_detail", args=[listing.public_id]),
            }
        )
    links.append({"label": "Open the queue", "url": reverse("staff_flags")})

    return {
        "kind": "flag",
        "badge": "Price flag",
        "tone": "warn",
        "title": flag.listing_title,
        "meta": "%s · %s"
        % (
            flag.category_name,
            "₱%s / %s" % (f"{flag.price:,.2f}", flag.unit),
        ),
        "summary": _flag_summary(flag),
        "tiles": tiles,
        "bars": bars,
        "bars_caption": "This price beside the marketplace reference range",
        "checks_title": "Why this is in the queue",
        "checks": checks,
        "related_title": "This farmer's other open listings",
        "related": related,
        "action": {
            "url": reverse("staff_flag_resolve", args=[flag.pk]),
            "outcome_name": "outcome",
            "note_label": "Note (optional)",
            "buttons": [
                {"label": "Clear flag", "value": PriceFlag.Status.CLEARED},
                {
                    "label": "Mark actioned",
                    "value": PriceFlag.Status.ACTIONED,
                    "tone": "primary",
                },
            ],
        },
        "links": links,
    }


def _flag_summary(flag):
    if flag.ratio is None or flag.median_price is None:
        return "A staff member put this asking price in the queue."
    word = "above" if flag.ratio > Decimal("1") else "below"
    return (
        "The asking price sits %.0f%% %s the category median. A price far from "
        "the median may be a typo, a different unit, or a market that moved."
        % (abs(flag.ratio - 1) * 100, word)
    )


def _report_detail(report):
    tiles = [
        {
            "label": "Filed",
            "value": timezone.localtime(report.created_at).strftime("%b %d"),
            "note": "%s ago" % timesince(report.created_at).split(",")[0],
        },
        {
            "label": "Kind",
            "value": report.get_kind_display(),
            "note": "report type",
        },
        {
            "label": "Reason",
            "value": report.get_reason_display(),
            "note": "what the reporter chose",
        },
        {
            "label": "Reporter",
            "value": _name(report.reporter),
            "note": "account that filed it",
        },
    ]

    earlier = []
    checks = [
        "Reason given: %s." % report.get_reason_display(),
        "Subject: %s." % report.subject_label,
    ]
    if report.message:
        checks.append("The reporter's message is below, word for word.")
    earlier = list(
        Report.objects.filter(subject_label=report.subject_label)
        .exclude(pk=report.pk)
        .select_related("reporter__profile")
        .order_by("-created_at", "-id")[:3]
    )
    checks.append(
        "Earlier reports on this subject: %s." % len(earlier)
        if earlier
        else "This is the first report on this subject."
    )

    links = [{"label": "Open report", "url": reverse("staff_report_detail", args=[report.pk])}]
    if report.listing is not None:
        links.append(
            {
                "label": "Open listing",
                "url": reverse("listing_detail", args=[report.listing.public_id]),
            }
        )
    links.append({"label": "Open the queue", "url": reverse("staff_reports")})

    return {
        "kind": "report",
        "badge": "Complaint",
        "tone": "info",
        "title": report.subject_label,
        "meta": "%s · %s"
        % (report.get_kind_display(), report.get_reason_display()),
        "summary": report.message,
        "tiles": tiles,
        "bars": [],
        "bars_caption": "",
        "checks_title": "What is known",
        "checks": checks,
        "related_title": "Earlier reports on this subject",
        "related": [
            {
                "title": row.subject_label,
                "subtitle": "%s · %s ago"
                % (row.get_status_display(), timesince(row.created_at).split(",")[0]),
                "url": reverse("staff_report_detail", args=[row.pk]),
            }
            for row in earlier
        ],
        "action": {
            "url": reverse("staff_report_resolve", args=[report.pk]),
            "outcome_name": "outcome",
            "note_label": "Resolution note",
            "buttons": [
                {
                    "label": "Resolved",
                    "value": Report.Status.RESOLVED,
                    "tone": "primary",
                },
                {"label": "Dismissed", "value": Report.Status.DISMISSED},
            ],
        },
        "links": links,
    }


def _totals():
    since = timezone.now() - timedelta(days=7)
    listings = Listing.objects.aggregate(
        active=Count("pk", filter=Q(status=Listing.Status.ACTIVE)),
        sold_out=Count("pk", filter=Q(status=Listing.Status.SOLD_OUT)),
    )
    deals = Order.objects.aggregate(
        week=Count("pk", filter=Q(created_at__gte=since)),
        gross=Sum("total"),
    )
    return [
        {"label": "Active listings", "value": listings["active"]},
        {"label": "Sold out", "value": listings["sold_out"]},
        {"label": "Deals (7 days)", "value": deals["week"]},
        {"label": "Gross agreed", "value": _money(deals["gross"] or 0)},
    ]


def _summary(flags, reports):
    if not flags and not reports:
        return "Nothing is waiting for review."
    parts = []
    if flags:
        parts.append("%s price flag%s" % (flags, "" if flags == 1 else "s"))
    if reports:
        parts.append("%s complaint%s" % (reports, "" if reports == 1 else "s"))
    return "%s open." % " and ".join(parts)


def _money(value):
    if value is None:
        return "—"
    return "₱%s" % f"{value:,.2f}"


def _name(user):
    if user is None:
        return "a deleted account"
    profile = getattr(user, "profile", None)
    if profile is not None:
        return profile.public_name
    return user.get_username()
