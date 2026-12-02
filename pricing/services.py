"""Rules that turn marketplace listings into a reference price.

A commodity is a category plus a unit. A day's row is a snapshot of the
asking prices that were on the market that day, so the daily command writes
it once and nothing rewrites it.
"""

import statistics
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from listings.models import Listing

from .models import ExternalPrice, ReferencePrice

# Asking prices older than this are no longer the market a farmer sees today.
SAMPLE_DAYS = 30
# Fewer listings than this make a median meaningless.
MIN_SAMPLE = 5
# The listing price is a centavo amount, so the range is compared at one.
CENT = Decimal("0.01")


def median_price(prices):
    """The middle asking price, or None when the sample is empty."""

    return statistics.median(prices) if prices else None


def category_medians():
    """Median asking price per category, for categories with enough listings.

    This is the staff monitor's baseline: it judges a price against its
    category. Free listings have no price, and draft or archived rows are not
    on the market, so both are left out of the sample.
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
        name: median_price(prices)
        for name, prices in samples.items()
        if len(prices) >= MIN_SAMPLE
    }


def summarise(prices):
    """Sample size, median and middle half, or None for a thin sample.

    The range is the middle half — the 25th to 75th percentile — not the
    cheapest and dearest listing, so one absurd price cannot stretch it.
    """

    prices = sorted(prices)
    if len(prices) < MIN_SAMPLE:
        return None
    low, _, high = statistics.quantiles(prices, n=4, method="inclusive")
    return {
        "sample_size": len(prices),
        "median": median_price(prices),
        "low": low.quantize(CENT),
        "high": high.quantize(CENT),
    }


def snapshot(trading_date=None):
    """Write one row per commodity for the trading day.

    A row that already exists is left exactly as it was: the day was measured
    once, and a later run, or a farmer editing a listing afterwards, must not
    rewrite what the market looked like then. Returns the rows written and how
    many commodities were left alone.
    """

    trading_date = trading_date or timezone.localdate()
    since = timezone.now() - timedelta(days=SAMPLE_DAYS)
    rows = Listing.objects.filter(
        status=Listing.Status.ACTIVE,
        is_free=False,
        price__isnull=False,
        farmer__is_active=True,
        created_at__gte=since,
    ).values_list("category_id", "unit", "price")

    samples = {}
    for category_id, unit, price in rows:
        samples.setdefault((category_id, unit), []).append(price)

    written = []
    kept = 0
    for (category_id, unit), prices in samples.items():
        summary = summarise(prices)
        if summary is None:
            continue
        row, created = ReferencePrice.objects.get_or_create(
            category_id=category_id,
            unit=unit,
            trading_date=trading_date,
            defaults=summary,
        )
        if created:
            written.append(row)
        else:
            kept += 1
    return written, kept


def latest_reference(category, unit=None):
    """The newest snapshot for a commodity, or for a whole category."""

    rows = ReferencePrice.objects.filter(
        trading_date__lte=timezone.localdate()
    )
    if category is not None:
        rows = rows.filter(category=category)
    if unit is not None:
        rows = rows.filter(unit=unit)
    return rows.order_by("-trading_date", "-id").first()


def history(category, unit, since=None, until=None):
    """The snapshots for a commodity inside a date range, newest first."""

    rows = ReferencePrice.objects.filter(category=category, unit=unit)
    if since is not None:
        rows = rows.filter(trading_date__gte=since)
    if until is not None:
        rows = rows.filter(trading_date__lte=until)
    return rows.order_by("-trading_date", "-id")


def comparisons():
    """Each commodity's latest reference against the published external price.

    The two numbers only compare when they describe the same market, so the
    external row is the newest one on or before the reference's day. A
    commodity with no published row still appears, marked as missing rather
    than dropped from the page.
    """

    rows = ReferencePrice.objects.select_related("category").order_by(
        "category__name",
        "unit",
        "-trading_date",
        "-id",
    )
    latest = {}
    for row in rows:
        latest.setdefault((row.category_id, row.unit), row)

    result = []
    for (category_id, unit), reference in latest.items():
        external = (
            ExternalPrice.objects.filter(
                category_id=category_id,
                unit=unit,
                price_date__lte=reference.trading_date,
            )
            .order_by("-price_date", "-id")
            .first()
        )
        variance = None
        if external is not None:
            variance = (
                (reference.median - external.price) / external.price * 100
            ).quantize(CENT)
        result.append(
            {
                "reference": reference,
                "external": external,
                "variance": variance,
            }
        )
    result.sort(key=lambda row: row["reference"].category.name.lower())
    return result
