"""Staff-only visibility into listings, prices and transactions."""

from datetime import timedelta
from decimal import Decimal
from statistics import median

from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count, Sum
from django.shortcuts import render
from django.utils import timezone

from accounts.models import Profile
from listings.models import Listing
from orders.models import Order

# Each feed is a sample: the panel is for spotting something odd today, and the
# admin remains the place to edit a row.
FEED_SIZE = 20
# A price this many times above or below its category's median is worth a look.
OUTLIER_RATIO = 3
# Fewer rows than this make a median meaningless; the category is skipped.
MIN_SAMPLE = 5


def category_medians():
    """Median asking price per category, for categories with enough listings.

    Free listings have no price, and drafts or archived rows are not on the
    market, so both are left out of the sample.
    """

    rows = Listing.objects.filter(
        status=Listing.Status.ACTIVE,
        is_free=False,
        price__isnull=False,
    ).values_list("category__name", "price")

    samples = {}
    for name, price in rows:
        samples.setdefault(name, []).append(price)
    return {
        name: median(prices)
        for name, prices in samples.items()
        if len(prices) >= MIN_SAMPLE
    }


def price_outliers(medians):
    """Listings far from their category's median, furthest first."""

    listings = (
        Listing.objects.filter(
            status__in=(
                Listing.Status.ACTIVE,
                Listing.Status.SOLD_OUT,
            ),
            is_free=False,
            price__isnull=False,
        )
        .select_related("category", "farmer__profile")
    )

    outliers = []
    for listing in listings:
        centre = medians.get(listing.category.name)
        if not centre:
            continue
        ratio = listing.price / centre
        if ratio >= OUTLIER_RATIO or ratio <= Decimal(1) / OUTLIER_RATIO:
            outliers.append(
                {"listing": listing, "median": centre, "ratio": ratio}
            )

    outliers.sort(key=lambda row: -abs(row["ratio"] - 1))
    return outliers[:FEED_SIZE]


@staff_member_required
def monitor(request):
    """Recent listings, asking prices and deals, with the price outliers."""

    since = timezone.now() - timedelta(days=7)
    regardless = Order.objects.all()

    medians = category_medians()
    roles = {
        row["role"]: row["count"]
        for row in Profile.objects.values("role").annotate(count=Count("id"))
    }

    return render(
        request,
        "staffpanel/monitor.html",
        {
            "farmer_count": roles.get(Profile.Role.FARMER, 0),
            "buyer_count": roles.get(Profile.Role.BUYER, 0),
            "active_count": Listing.objects.filter(
                status=Listing.Status.ACTIVE
            ).count(),
            "sold_out_count": Listing.objects.filter(
                status=Listing.Status.SOLD_OUT
            ).count(),
            "order_count": regardless.count(),
            "week_order_count": regardless.filter(created_at__gte=since).count(),
            "gross": regardless.aggregate(total=Sum("total"))["total"] or 0,
            "recent_listings": (
                Listing.objects.select_related("category", "farmer__profile")
                .order_by("-created_at", "-id")[:FEED_SIZE]
            ),
            "recent_orders": (
                Order.objects.select_related("buyer__profile", "farmer__profile")
                .order_by("-created_at", "-id")[:FEED_SIZE]
            ),
            "outliers": price_outliers(medians),
            "medians": sorted(medians.items()),
            "median_ratio": OUTLIER_RATIO,
            "min_sample": MIN_SAMPLE,
        },
    )
