from datetime import timedelta

from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_date

from listings.models import Category, Listing

from .services import MIN_SAMPLE, history, latest_reference

# An empty range opens on the last month; a named range is capped so one
# request cannot walk the whole log.
HISTORY_DAYS = 30
HISTORY_CAP_DAYS = 366
HISTORY_PER_PAGE = 24


def reference_lookup(request):
    """The market reference under the listing form's category and unit.

    Read-only: every response is a small fragment, and no request here writes
    a price. The form sends both fields, so an unknown category or unit shows
    the same prompt instead of a number.
    """

    slug = (request.GET.get("category") or "").strip()
    category = Category.objects.filter(slug=slug).first() if slug else None
    unit = request.GET.get("unit") or ""
    if unit not in Listing.Unit.values:
        unit = ""

    reference = None
    if category is not None and unit:
        reference = latest_reference(category, unit)

    return render(
        request,
        "pricing/_reference_panel.html",
        {
            "category": category,
            "unit": unit,
            "reference": reference,
            "min_sample": MIN_SAMPLE,
            "has_commodity": category is not None and bool(unit),
        },
    )


def reference_history(request):
    """The logged reference price for one commodity, by date range.

    Read-only: the page is the permanent history of rows the daily command
    wrote, so a past day is visible but never edited from here.
    """

    slug = (request.GET.get("category") or "").strip()
    category = (
        Category.objects.filter(slug=slug).first() if slug else None
    )
    unit = request.GET.get("unit") or ""
    if unit not in Listing.Unit.values:
        unit = ""

    today = timezone.localdate()
    since = parse_date(request.GET.get("from") or "")
    until = parse_date(request.GET.get("to") or "")
    if since is None:
        since = today - timedelta(days=HISTORY_DAYS - 1)
    if until is None:
        until = today
    # A range typed backwards means the same window, not an empty page.
    if since > until:
        since, until = until, since
    if (until - since).days >= HISTORY_CAP_DAYS:
        since = until - timedelta(days=HISTORY_CAP_DAYS - 1)

    page_obj = None
    if category is not None and unit:
        page_obj = Paginator(
            history(category, unit, since=since, until=until),
            HISTORY_PER_PAGE,
        ).get_page(request.GET.get("page"))

    return render(
        request,
        "pricing/history.html",
        {
            "categories": Category.objects.order_by("name"),
            "category": category,
            "unit": unit,
            "since": since,
            "until": until,
            "page_obj": page_obj,
            "unit_choices": Listing.Unit.choices,
            "has_commodity": category is not None and bool(unit),
        },
    )
