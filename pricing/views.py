from django.shortcuts import render

from listings.models import Category, Listing

from .services import MIN_SAMPLE, latest_reference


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
