import math
from datetime import timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, InvalidOperation
from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import (
    BooleanField,
    Count,
    Exists,
    F,
    IntegerField,
    Max,
    Min,
    OuterRef,
    Q,
    Subquery,
    Value,
)
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render, resolve_url
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_http_methods, require_POST

from accounts.locations import capture_barangay
from accounts.models import Follow, Profile, User
from config.throttling import allow as allow_request, client_address
from notifications.services import (
    notify_listing_restocked,
    notify_saved_search_matches,
)
from pricing.services import MIN_SAMPLE, latest_reference

from . import locations as places
from . import search as fuzzy
from .forms import ListingForm, SavedSearchForm, photo_total_error
from .models import (
    Category,
    Listing,
    ListingLike,
    PublicMarket,
    SavedSearch,
)

PUBLIC_LISTING_STATUSES = (Listing.Status.ACTIVE, Listing.Status.SOLD_OUT)
LISTINGS_PER_PAGE = 24
SEARCH_QUERY_MAX_LENGTH = 100
SUGGESTION_LIMIT = 8
# The typo fallback scores listings in Python, so it only scans a bounded
# window of the newest public rows and only when the exact search found
# nothing. Growing past this needs a trigram index, not a bigger window.
FUZZY_CANDIDATE_LIMIT = 1000
SEARCH_BANNER_COUNT = 3
# The landing page's tabs. Each one is a real order or filter, so a tab is a
# plain link and works with no JavaScript.
SORT_NEWEST = "newest"
SORT_PRICE = "price"
SORT_FREE = "free"
SORT_FOLLOWING = "following"
SORT_VALUES = (SORT_NEWEST, SORT_PRICE, SORT_FREE, SORT_FOLLOWING)
SORT_OPTIONS = (
    (SORT_NEWEST, _("Newest")),
    (SORT_PRICE, _("Lowest price")),
    (SORT_FREE, _("Free first")),
    (SORT_FOLLOWING, _("Followed farmers")),
)
# Saved searches the landing page's panel lists before its "Manage" link.
SEARCH_PANEL_SAVED_SEARCHES = 3
# Parent categories in the landing page's sideways strip.
CATEGORY_STRIP_LIMIT = 12
LOCATION_QUERY_MAX_LENGTH = 100
LOCATION_MIN_QUERY_LENGTH = 2
# The price card's handle step: this many stops from the cheapest asking
# price to the dearest, so both handles always sit on a price a farmer typed.
PRICE_STEPS = 20
MARKET_QUERY_MAX_LENGTH = 255
# Nearby markets are straight-line distances from the typed location. The
# first radius covers a municipality; when a rural location has nothing mapped
# that close, one wider pass answers instead of an empty panel.
MARKET_RADIUS_KM = 25
MARKET_WIDE_RADIUS_KM = 50
MARKET_RESULT_LIMIT = 8
MARKET_KM_PER_DEGREE = 111.0


def client_identity(request):
    """Throttle key that also exists for anonymous visitors.

    Signed-in users are counted per account; anonymous visitors per client
    address, resolved by the same helper the app-wide cap uses so both honour
    ``TRUST_X_FORWARDED_PROTO``. Keying on ``REMOTE_ADDR`` alone put every
    anonymous visitor behind one proxy into a single bucket, and one busy
    client could then use up the search budget for all of them.
    """

    if request.user.is_authenticated:
        return f"user:{request.user.pk}"
    return f"ip:{client_address(request)}"


def search_allowed(request, scope):
    """Count one typo-tolerant lookup for this client and report if allowed."""

    limit, window = settings.SEARCH_RATE
    return allow_request(
        scope,
        client_identity(request),
        limit=limit,
        window=window,
    )


def with_likes_total(queryset):
    """Annotate ``likes_total`` without joining the likes table.

    ``Count("likes")`` adds a ``LEFT OUTER JOIN`` and ``GROUP BY``, which also
    slows ``Paginator.count``. A correlated subquery keeps the count query on
    the listings table alone.
    """

    return queryset.annotate(
        likes_total=Coalesce(
            Subquery(
                ListingLike.objects.filter(listing=OuterRef("pk"))
                .values("listing")
                .annotate(total=Count("pk"))
                .values("total"),
                output_field=IntegerField(),
            ),
            0,
        )
    )


def with_is_liked(queryset, user):
    """Annotate ``is_liked`` for the signed-in user; false for anonymous."""

    if not user.is_authenticated:
        return queryset.annotate(
            is_liked=Value(False, output_field=BooleanField())
        )
    liked = ListingLike.objects.filter(listing=OuterRef("pk"), user=user)
    return queryset.annotate(is_liked=Exists(liked))


def listing_limit_message(user):
    """Return why ``user`` cannot create another listing, or ``None``.

    Archived and expired listings are excluded from the open cap but still
    count toward the rolling daily creation limit.
    """

    open_count = user.listings.exclude(
        status__in=[Listing.Status.ARCHIVED, Listing.Status.EXPIRED]
    ).count()
    if open_count >= Listing.MAX_OPEN_LISTINGS:
        return (
            f"You can keep at most {Listing.MAX_OPEN_LISTINGS} open listings. "
            "Archive or delete one before creating another."
        )

    created_today = user.listing_creation_events.filter(
        created_at__gte=timezone.now() - timedelta(days=1)
    ).count()
    if created_today >= Listing.MAX_LISTINGS_PER_DAY:
        return (
            f"You can create at most {Listing.MAX_LISTINGS_PER_DAY} listings "
            "in 24 hours. Try again later."
        )
    return None


def farmer_required(view_func):
    """Allow only authenticated accounts that registered as farmers."""

    @login_required
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if request.user.profile.role != Profile.Role.FARMER:
            raise PermissionDenied("Only farmer accounts can sell produce.")
        return view_func(request, *args, **kwargs)

    return wrapped


def parse_price(raw):
    """A non-negative peso amount from a query string, or ``None``.

    Anything unparseable is ignored rather than rejected, so a stray character
    in a URL never turns browse into an error page.
    """

    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite() or value < 0:
        return None
    return value


def browse_listings():
    """Public listings with the joins and ordering every browse query needs."""

    return (
        Listing.objects.public()
        .select_related("category", "farmer__profile")
        .prefetch_related("images")
        .order_by("-created_at", "-id")
    )


def with_follow_boost(queryset, user):
    """Put a signed-in visitor's followed farmers first on the feed.

    Newest-first order stays inside each group and `-id` keeps pagination
    stable. Anonymous visitors keep the plain order, so the public feed does
    not change for them, and a visitor with no follows sees today's order.
    """

    if user is None or not user.is_authenticated:
        return queryset
    follows = Follow.objects.filter(follower=user, farmer=OuterRef("farmer"))
    return queryset.annotate(is_followed=Exists(follows)).order_by(
        "-is_followed", "-created_at", "-id"
    )


def fuzzy_listing_ids(tokens):
    """IDs of public listings whose words are close to every token.

    Only used when the exact search finds nothing, so a typo such as
    "tomatos" still surfaces "Tomatoes". Bounded to the newest
    ``FUZZY_CANDIDATE_LIMIT`` public rows: this is a correction for an empty
    result, not a replacement for indexed search.
    """

    # Only the four searchable columns are fetched: instantiating a thousand
    # Listing rows (and their farmer/profile relations) just to score text
    # wasted memory and model setup on every empty-result query. The related
    # columns arrive in the same single query.
    candidates = (
        Listing.objects.public()
        .order_by("-created_at", "-id")
        .values_list(
            "pk",
            "title",
            "description",
            "category__name",
            "farmer__profile__display_name",
        )[:FUZZY_CANDIDATE_LIMIT]
    )
    scored = []
    for pk, title, description, category_name, seller in candidates:
        score = fuzzy.score(
            tokens,
            " ".join((title, description, category_name or "", seller or "")),
        )
        if score:
            scored.append((score, pk))
    scored.sort(reverse=True)
    return [pk for _, pk in scored[:LISTINGS_PER_PAGE]]


def search_banners(tokens, categories):
    """Categories worth linking above the results, best match first."""

    if not tokens:
        return []
    scored = []
    for category in categories:
        score = fuzzy.score(tokens, category.name)
        if score:
            scored.append((score, len(category.name), category))

    scored.sort(key=lambda item: (-item[0], item[1], item[2].name))
    return [category for _, _, category in scored[:SEARCH_BANNER_COUNT]]


def saved_search_params(search):
    """The browse query parameters of one saved search."""

    params = {}
    if search.query:
        params["q"] = search.query
    if search.category_id:
        params["category"] = search.category.slug
    if search.condition:
        params["condition"] = search.condition
    if search.pricing:
        params["pricing"] = search.pricing
    if search.location:
        params["location"] = search.location
    if search.min_price is not None:
        params["min_price"] = f"{search.min_price:.2f}"
    if search.max_price is not None:
        params["max_price"] = f"{search.max_price:.2f}"
    return params


def saved_search_url(search):
    """The landing page chip's link: the marketplace, already filtered."""

    params = saved_search_params(search)
    base = reverse("listings")
    return f"{base}?{urlencode(params)}" if params else base


def price_range(low, high):
    """The price card's ends, its handle step and its five scale labels.

    The ends are whole peso steps, which keeps both handles on a price a farmer
    typed, and the labels are the four quarters between them.
    """

    span = high - low
    step = max(
        Decimal("1"),
        (span / PRICE_STEPS).quantize(Decimal("1"), rounding=ROUND_CEILING),
    )
    start = (low / step).to_integral_value(rounding=ROUND_FLOOR) * step
    end = start + step * PRICE_STEPS
    scale = [
        (start + (end - start) * Decimal(quarter) / Decimal(4)).quantize(
            Decimal("1")
        )
        for quarter in range(5)
    ]
    return {"low": start, "high": end, "step": step}, scale


def browse_filters(request, listings, categories):
    """Filter and order one listing queryset from the browse query string.

    The marketplace and a category page call this one function, so the
    two can never disagree about what a filter means. The category
    parameter is not read here: browse applies it before the call, and a
    category page never leaves its category. Returns
    ``(listings, selections)``.
    """

    base = listings
    query = (request.GET.get("q") or "").strip()[:SEARCH_QUERY_MAX_LENGTH]
    tokens = fuzzy.tokenize(query)
    fuzzy_applied = False
    if query:
        # AND across words, OR across columns: "fresh tomatoes" finds a listing
        # whose title has one word and description the other. Portable across
        # SQLite and Postgres; move to full-text or trigram indexes when the
        # table outgrows a sequential scan.
        for term in query.split():
            listings = listings.filter(
                Q(title__icontains=term)
                | Q(description__icontains=term)
                | Q(category__name__icontains=term)
                | Q(farmer__profile__display_name__icontains=term)
            )

        # Typo fallback: only when the exact search is empty, so a working
        # query never pays for the Python scan. Once a client exceeds its
        # search budget the page still renders normally, just without the
        # correction: an empty result is the same answer a typo the scorer
        # does not recognise would get.
        if not listings.exists() and search_allowed(request, "search-fuzzy"):
            matched_ids = fuzzy_listing_ids(tokens)
            if matched_ids:
                # Rebuild from the caller's own queryset, so a typo corrected
                # on a category page stays inside that category.
                listings = base.filter(pk__in=matched_ids)
                fuzzy_applied = True

    condition = (request.GET.get("condition") or "").strip()
    if condition not in Listing.Condition.values:
        condition = ""
    if condition:
        listings = listings.filter(condition=condition)

    pricing = (request.GET.get("pricing") or "").strip()
    if pricing not in {"free", "paid"}:
        pricing = ""
    if pricing == "free":
        listings = listings.filter(is_free=True)
    elif pricing == "paid":
        listings = listings.filter(is_free=False)

    location_query = (request.GET.get("location") or "").strip()[
        :SEARCH_QUERY_MAX_LENGTH
    ]
    if location_query:
        # A barangay query already matches, because the form stores the whole
        # "Market View, Lucena City, Quezon" label; resolving through PSGC first
        # also forgives a typo the raw substring would miss.
        place = places.match_location(location_query)
        match = Q(meetup_location__icontains=location_query)
        if place and place.name.casefold() != location_query.casefold():
            match |= Q(meetup_location__icontains=place.name)
        listings = listings.filter(match)

    # The price card's ends are measured on the matches so far, before the band
    # itself, so its labels do not change while a handle moves.
    ends = listings.filter(price__isnull=False).aggregate(
        low=Min("price"), high=Max("price")
    )
    price_bounds = None
    price_scale = []
    if ends["low"] is not None:
        price_bounds, price_scale = price_range(ends["low"], ends["high"])

    # A price range never matches a free listing, whose price is NULL.
    min_price = parse_price(request.GET.get("min_price"))
    max_price = parse_price(request.GET.get("max_price"))
    if min_price is not None:
        listings = listings.filter(price__gte=min_price)
    if max_price is not None:
        listings = listings.filter(price__lte=max_price)

    # The tab strip. An unknown value, and "followed farmers" for a visitor
    # with no account, fall back to today's newest-first order.
    sort = (request.GET.get("sort") or "").strip()
    if sort not in SORT_VALUES:
        sort = SORT_NEWEST
    if sort == SORT_FOLLOWING and not request.user.is_authenticated:
        sort = SORT_NEWEST
    if sort == SORT_FOLLOWING:
        listings = listings.filter(
            farmer__in=Follow.objects.filter(follower=request.user).values(
                "farmer"
            )
        )
    elif sort == SORT_PRICE:
        # Free listings hold no price, so a price order puts them last.
        listings = listings.order_by(
            F("price").asc(nulls_last=True),
            "-created_at",
            "-id",
        )
    elif sort == SORT_FREE:
        listings = listings.order_by("-is_free", "-created_at", "-id")

    return listings, {
        "query": query,
        "tokens": tokens,
        "fuzzy_applied": fuzzy_applied,
        "selected_condition": condition,
        "selected_pricing": pricing,
        "selected_location": location_query,
        "min_price": min_price,
        "max_price": max_price,
        "price_bounds": price_bounds,
        "price_scale": price_scale,
        "selected_sort": sort,
        "condition_label": dict(Listing.Condition.choices).get(
            condition, _("Any")
        ),
        "pricing_label": {"free": _("Free"), "paid": _("Paid")}.get(
            pricing, _("Any")
        ),
        # The search text is not one of the sheet's five filters, and the
        # category is the caller's own parameter.
        "filter_count": sum(
            bool(value)
            for value in (
                condition,
                pricing,
                location_query,
                min_price is not None or max_price is not None,
            )
        ),
        "has_filters": bool(
            query
            or condition
            or pricing
            or location_query
            or min_price is not None
            or max_price is not None
        ),
    }


def listings_view(request):
    """Landing page and public marketplace: search, tabs, filters, grid."""

    categories = list(Category.objects.all())
    listings = browse_listings()
    listings = with_is_liked(with_likes_total(listings), request.user)
    listings = with_follow_boost(listings, request.user)

    category_slug = (request.GET.get("category") or "").strip()
    if category_slug not in {category.slug for category in categories}:
        category_slug = ""
    if category_slug:
        listings = listings.filter(category__slug=category_slug)

    listings, selections = browse_filters(request, listings, categories)
    page_obj = Paginator(listings, LISTINGS_PER_PAGE).get_page(
        request.GET.get("page")
    )

    # The banner counts the whole market, not the filtered page: it is the
    # marketplace's size, and it must not change when a visitor types.
    public_listings = Listing.objects.public()
    stats = {
        "listings": public_listings.count(),
        "farmers": public_listings.values("farmer").distinct().count(),
        # Parent categories, the same groups the strip shows, so the banner
        # and the row above it describe the same catalogue.
        "categories": sum(
            1 for category in categories if category.parent_id is None
        ),
    }

    # The search panel: this visitor's saved searches, each with how many
    # public listings match it today.
    saved_search_chips = []
    if request.user.is_authenticated:
        saved_searches = (
            SavedSearch.objects.filter(user=request.user)
            .select_related("category")
            .order_by("-created_at", "-id")[:SEARCH_PANEL_SAVED_SEARCHES]
        )
        for search in saved_searches:
            saved_search_chips.append(
                {
                    "id": search.pk,
                    "label": search.label,
                    "count": search.public_matches().count(),
                    "url": saved_search_url(search),
                }
            )

    # "Followed farmers" only means something to a signed-in visitor.
    sort_options = [
        option
        for option in SORT_OPTIONS
        if option[0] != SORT_FOLLOWING or request.user.is_authenticated
    ]

    category_tiles = [
        category for category in categories if category.parent_id is None
    ][:CATEGORY_STRIP_LIMIT]
    # The market banner's photograph: the first parent category that has one.
    # A clone with no photos keeps the plain green card.
    banner_photo = next(
        (
            category.icon.url
            for category in category_tiles
            if category.icon
        ),
        "",
    )

    # The browse page fetches this same view with a fragment header while the
    # visitor types, so only the results block is swapped.
    template = (
        "listings/_results.html"
        if request.headers.get("X-Listings-Fragment") == "1"
        else "listings/listings.html"
    )

    return render(
        request,
        template,
        {
            "page_obj": page_obj,
            "listings": page_obj.object_list,
            "categories": categories,
            "conditions": Listing.Condition.choices,
            "pricing_options": (("free", "Free"), ("paid", "Paid")),
            **selections,
            "selected_category": category_slug,
            "selected_category_pk": next(
                (
                    category.pk
                    for category in categories
                    if category.slug == category_slug
                ),
                None,
            ),
            # The sheet's rows show their current answer, and the footer counts
            # the five filters (the search text is not one of them). Browse
            # owns the category, so it counts as one more filter here.
            "category_label": next(
                (
                    category.name
                    for category in categories
                    if category.slug == category_slug
                ),
                _("All"),
            ),
            "filter_count": selections["filter_count"]
            + (1 if category_slug else 0),
            "has_filters": selections["has_filters"] or bool(category_slug),
            "category_banners": search_banners(
                selections["tokens"], categories
            ),
            "category_tiles": category_tiles,
            "banner_photo": banner_photo,
            "stats": stats,
            "sort_options": sort_options,
            "saved_search_chips": saved_search_chips,
        },
    )


def listing_suggestions(request):
    """JSON autocomplete for the browse search box.

    Categories come first because they are the taxonomy's own words: typing
    "mang" offers Mango and Mangosteen, and clicking one fills the box and
    searches. Public listing titles fill the rest of the list. Matching is
    prefix-first, then substring, then typo-tolerant, so "mangoosten" still
    finds "Mangosteen".
    """

    query = (request.GET.get("q") or "").strip()[:SEARCH_QUERY_MAX_LENGTH]
    if not search_allowed(request, "search-suggest"):
        response = JsonResponse(
            {
                "query": query,
                "suggestions": [],
                "detail": "Too many searches. Try again in a minute.",
            },
            status=429,
        )
        response["Retry-After"] = str(settings.SEARCH_RATE[1])
        return response

    tokens = fuzzy.tokenize(query)
    suggestions = []
    seen = set()

    if tokens:
        ranked = []
        prefix = []
        for category in Category.objects.all():
            score = fuzzy.score(tokens, category.name)
            if not score:
                continue
            entry = (score, len(category.name), category.name, category)
            ranked.append(entry)
            if fuzzy.is_prefix_match(tokens, category.name):
                prefix.append(entry)
        # Literal prefix matches first; a misspelling only falls back to the
        # wider substring/typo list when nothing starts with what was typed.
        matches = prefix or ranked
        matches.sort(key=lambda item: (-item[0], item[1], item[2]))

        for _, _, name, category in matches[:SUGGESTION_LIMIT]:
            seen.add(fuzzy.normalize(name))
            suggestions.append(
                {
                    "label": name,
                    "query": name,
                    "kind": "category",
                    "url": reverse(
                        "category_detail", args=[category.public_id, category.slug]
                    ),
                }
            )

        # Newest first so the slice stays bounded by the listing index. A
        # DISTINCT over every public title would do unbounded work before the
        # limit, which is the wrong shape for a keystroke lookup.
        titles = (
            Listing.objects.public()
            .order_by("-created_at", "-id")
            .values_list("title", flat=True)[:FUZZY_CANDIDATE_LIMIT]
        )
        title_matches = []
        prefix_titles = []
        title_seen = set()
        for title in titles:
            key = fuzzy.normalize(title)
            if key in seen or key in title_seen:
                continue
            title_seen.add(key)
            score = fuzzy.score(tokens, title)
            if not score:
                continue
            entry = (score, len(title), title)
            title_matches.append(entry)
            if fuzzy.is_prefix_match(tokens, title):
                prefix_titles.append(entry)
        title_matches = prefix_titles or title_matches
        title_matches.sort(key=lambda item: (-item[0], item[1], item[2]))

        for _, _, title in title_matches[: SUGGESTION_LIMIT - len(suggestions)]:
            suggestions.append(
                {
                    "label": title,
                    "query": title,
                    "kind": "listing",
                    "url": "",
                }
            )

    return JsonResponse(
        {"query": query, "suggestions": suggestions[:SUGGESTION_LIMIT]}
    )


@require_http_methods(["GET"])
def location_suggestions(request):
    """JSON place suggestions for a location field.

    Searches the PSA PSGC list (``listings/locations.py``) rather than a
    public geocoder: those carry cities but not barangays -- Lucena's Market
    View is missing from OpenStreetMap entirely -- and Nominatim's usage
    policy forbids autocomplete. The listing form and the browse filter both
    reach it, so anonymous visitors are served too; the per-visitor throttle,
    the two-character floor and the result cap keep it from becoming an open
    proxy.
    """

    query = (request.GET.get("q") or "").strip()[:LOCATION_QUERY_MAX_LENGTH]
    if len(query) < LOCATION_MIN_QUERY_LENGTH:
        return JsonResponse({"query": query, "suggestions": []})

    limit, window = settings.LOCATION_SUGGEST_RATE
    if not allow_request(
        "location-suggest",
        client_identity(request),
        limit=limit,
        window=window,
    ):
        response = JsonResponse(
            {
                "query": query,
                "suggestions": [],
                "detail": "Too many lookups. Try again in a minute.",
            },
            status=429,
        )
        response["Retry-After"] = str(window)
        return response

    return JsonResponse(
        {"query": query, "suggestions": places.suggest_locations(query)}
    )


def _distance_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in kilometres between two WGS84 points."""

    earth = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(d_lon / 2) ** 2
    )
    return earth * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _markets_near(latitude, longitude, radius_km):
    """Closest public markets within ``radius_km``, nearest first."""

    # A bounding box keeps the scan small and uses the lat/lon index; the
    # haversine pass then drops the corners of the box and produces the sort.
    lat_delta = radius_km / MARKET_KM_PER_DEGREE
    lon_delta = radius_km / (
        MARKET_KM_PER_DEGREE * max(math.cos(math.radians(latitude)), 0.01)
    )
    candidates = PublicMarket.objects.filter(
        latitude__gte=latitude - lat_delta,
        latitude__lte=latitude + lat_delta,
        longitude__gte=longitude - lon_delta,
        longitude__lte=longitude + lon_delta,
    )

    found = []
    for market in candidates:
        distance = _distance_km(
            latitude,
            longitude,
            float(market.latitude),
            float(market.longitude),
        )
        if distance <= radius_km:
            found.append((distance, market))
    found.sort(key=lambda item: (round(item[0], 3), item[1].name))
    return found[:MARKET_RESULT_LIMIT]


@login_required
@require_http_methods(["GET"])
def nearby_markets(request):
    """JSON public markets nearest the typed listing location.

    The location field is required and already resolves against the PSA PSGC
    list, so its row supplies the anchor. Markets come from this app's
    ``PublicMarket`` table (a committed OpenStreetMap snapshot), never from a
    live Overpass call: the same query used to take around 30 seconds from the
    browser and could fail outright. Login-gated for the same reason as
    ``location_suggestions`` -- only a farmer reaches the form, so this cannot
    become an open proxy.
    """

    query = (request.GET.get("location") or "").strip()[
        :MARKET_QUERY_MAX_LENGTH
    ]
    payload = {
        "query": query,
        "location": None,
        "radius_km": MARKET_RADIUS_KM,
        "markets": [],
    }
    if len(query) < LOCATION_MIN_QUERY_LENGTH:
        return JsonResponse(payload)

    limit, window = settings.LOCATION_SUGGEST_RATE
    if not allow_request(
        "location-markets",
        client_identity(request),
        limit=limit,
        window=window,
    ):
        payload["detail"] = "Too many lookups. Try again in a minute."
        response = JsonResponse(payload, status=429)
        response["Retry-After"] = str(window)
        return response

    place = places.resolve_location(query)
    if place is None or place.latitude is None or place.longitude is None:
        return JsonResponse(payload)

    latitude = float(place.latitude)
    longitude = float(place.longitude)
    radius = MARKET_RADIUS_KM
    found = _markets_near(latitude, longitude, radius)
    if not found:
        radius = MARKET_WIDE_RADIUS_KM
        found = _markets_near(latitude, longitude, radius)

    payload["location"] = {
        "label": place.label,
        "latitude": latitude,
        "longitude": longitude,
    }
    payload["radius_km"] = radius
    payload["markets"] = [
        {
            "id": market.pk,
            "name": market.name,
            "distance_km": round(distance, 1),
            "latitude": float(market.latitude),
            "longitude": float(market.longitude),
        }
        for distance, market in found
    ]
    return JsonResponse(payload)


def category_index(request):
    """Public index of parent categories with their subcategories."""

    categories = (
        Category.objects.filter(parent__isnull=True)
        .prefetch_related("children")
        .order_by("name")
    )

    return render(
        request,
        "listings/categories.html",
        {"categories": categories},
    )


def category_detail(request, public_id, slug=None):
    """Listings for one category, resolved by ``public_id``.

    The slug is decorative: a wrong or missing slug redirects to the canonical
    URL instead of 404ing, so an edited category name never breaks a link. A
    parent category rolls up its subcategories; a subcategory shows only its
    own listings. Only public listings are counted, matching browse.

    The page carries its own search, filters and sort, which stay inside the
    category: a shopper never loses the category by narrowing it.
    """

    category = (
        Category.objects.select_related("parent")
        .prefetch_related("children")
        .filter(public_id=public_id)
        .first()
    )
    if category is None:
        messages.error(request, "That category could not be found.")
        return redirect("category_index")

    if slug != category.slug:
        return redirect(
            "category_detail",
            public_id=category.public_id,
            slug=category.slug,
        )

    if category.parent_id is None:
        category_ids = [category.pk] + [
            child.pk for child in category.children.all()
        ]
    else:
        category_ids = [category.pk]

    listings = browse_listings().filter(category_id__in=category_ids)
    listings = with_is_liked(with_likes_total(listings), request.user)
    listings = with_follow_boost(listings, request.user)

    categories = list(Category.objects.all())
    listings, selections = browse_filters(request, listings, categories)
    page_obj = Paginator(listings, LISTINGS_PER_PAGE).get_page(
        request.GET.get("page")
    )

    # Every link on the strip and in the Category menu carries the filters the
    # shopper already set, so a move to a neighbouring category keeps them.
    carry = request.GET.copy()
    carry.pop("page", None)
    carry.pop("category", None)
    carry_query = carry.urlencode()

    def category_url(target):
        url = reverse("category_detail", args=[target.public_id, target.slug])
        return f"{url}?{carry_query}" if carry_query else url

    if category.parent_id is None:
        all_tile = {
            "label": _("All %(name)s") % {"name": category.name},
            "url": category_url(category),
            "current": True,
        }
        children = category.children.all().order_by("name")
        tiles = [
            {"category": child, "url": category_url(child), "current": False}
            for child in children
        ]
    else:
        parent = category.parent
        all_tile = {
            "label": _("All %(name)s") % {"name": parent.name},
            "url": category_url(parent),
            "current": False,
        }
        # The page itself comes first, marked as current, so the row opens on
        # where the shopper is; its siblings follow in name order.
        tiles = [
            {
                "category": category,
                "url": category_url(category),
                "current": True,
            }
        ] + [
            {
                "category": child,
                "url": category_url(child),
                "current": False,
            }
            for child in parent.children.all().order_by("name")
            if child.pk != category.pk
        ]

    # The Category menu lists the parent categories, the same groups the
    # landing strip shows. Moving to one keeps the filters already set.
    menu_categories = [
        {
            "category": parent,
            "url": category_url(parent),
            "current": parent.pk == (category.parent_id or category.pk),
        }
        for parent in categories
        if parent.parent_id is None
    ]

    # "Followed farmers" only means something to a signed-in visitor.
    sort_options = [
        option
        for option in SORT_OPTIONS
        if option[0] != SORT_FOLLOWING or request.user.is_authenticated
    ]
    selected_sort_label = dict(SORT_OPTIONS).get(
        selections["selected_sort"], SORT_OPTIONS[0][1]
    )

    # The page fetches itself with this header while the visitor types, so
    # only the results block is swapped.
    template = (
        "listings/_results.html"
        if request.headers.get("X-Listings-Fragment") == "1"
        else "listings/category_detail.html"
    )

    return render(
        request,
        template,
        {
            **selections,
            "category": category,
            # Every product, not just this page, and zero stays visible.
            "product_count": page_obj.paginator.count,
            "page_obj": page_obj,
            "listings": page_obj.object_list,
            "categories": categories,
            "conditions": Listing.Condition.choices,
            "pricing_options": (("free", "Free"), ("paid", "Paid")),
            "sort_options": sort_options,
            "selected_sort_label": selected_sort_label,
            "menu_categories": menu_categories,
            # The sheet's own category row is hidden here: the strip and the
            # Category menu change category, and a select would submit this
            # page with a slug it does not read.
            "hide_category_row": True,
            # The results block's saved-search button saves the category too.
            "selected_category": category.slug,
            "selected_category_pk": category.pk,
            "category_label": category.name,
            "category_banners": [],
            "strip_all": all_tile,
            "strip_tiles": tiles,
        },
    )


def listing_detail(request, public_id):
    listing = get_object_or_404(
        with_likes_total(
            Listing.objects.select_related(
                "category", "farmer__profile"
            ).prefetch_related("images", "markets")
        ),
        public_id=public_id,
    )

    is_owner = (
        request.user.is_authenticated and listing.farmer_id == request.user.id
    )
    if not is_owner and not (
        listing.is_public and listing.farmer.is_active
    ):
        raise Http404("Listing is not available.")

    is_liked = (
        request.user.is_authenticated
        and ListingLike.objects.filter(
            user=request.user,
            listing=listing,
        ).exists()
    )

    return render(
        request,
        "listings/listing_detail.html",
        {
            "listing": listing,
            "is_owner": is_owner,
            "can_like": listing.is_public
            and listing.farmer.is_active
            and not is_owner,
            # Starting a conversation is a buyer action (chat_start enforces
            # the same rule); keeping it apart from can_like means the Like
            # gate can never hide the Message and Offer buttons.
            "can_message": request.user.is_authenticated
            and request.user.profile.role == Profile.Role.BUYER
            and listing.is_public
            and listing.farmer.is_active
            and not is_owner,
            "is_liked": is_liked,
            # The marketplace's own price for this commodity, shown beside
            # the asking price so both sides see the same reference.
            "reference": latest_reference(listing.category, listing.unit),
            # A thin commodity has no stored row; the page says so instead of
            # leaving the price block without any market context.
            "has_commodity": listing.category_id is not None
            and bool(listing.unit),
            "min_sample": MIN_SAMPLE,
        },
    )


def _safe_destination(request, fallback):
    candidate = (
        request.POST.get("next")
        or request.GET.get("next")
        or request.META.get("HTTP_REFERER")
        or fallback
    )
    if url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return fallback


def _login_redirect_for(user_request, listing):
    """Send an anonymous like to login, returning to a page that accepts GET."""

    detail_url = reverse("listing_detail", args=[listing.public_id])
    target = _safe_destination(user_request, detail_url)
    login_url = resolve_url(settings.LOGIN_URL)
    return redirect(f"{login_url}?{urlencode({'next': target})}")


@require_POST
def listing_like_toggle(request, public_id):
    """Save or remove a listing for the signed-in user.

    The form sends the desired state, so a retried or double-submitted request
    is idempotent instead of flipping the result. Unliking works even after the
    listing left the public statuses; liking requires a public, active seller.
    """

    listing = get_object_or_404(
        Listing.objects.select_related("farmer"),
        public_id=public_id,
    )

    if not request.user.is_authenticated:
        return _login_redirect_for(request, listing)

    limit, window = settings.LIKE_RATE
    if not allow_request(
        "listing-like",
        request.user.pk,
        limit=limit,
        window=window,
    ):
        return HttpResponse(
            "Too many save requests. Try again in a minute.",
            status=429,
        )

    exists = ListingLike.objects.filter(
        user=request.user,
        listing=listing,
    ).exists()

    desired = request.POST.get("liked")
    if desired in {"0", "1"}:
        is_liked = desired == "1"
    else:
        is_liked = not exists

    self_save_blocked = False
    if is_liked:
        if listing.farmer_id == request.user.id:
            is_liked = exists
            # The htmx response carries the message instead: only the like
            # control is swapped, so no page renders a stored message there.
            self_save_blocked = True
        elif not (listing.is_public and listing.farmer.is_active):
            raise Http404("Listing is not available.")
        else:
            # get_or_create retries the lookup after a unique violation, so a
            # double submit cannot turn the second request into a 500.
            ListingLike.objects.get_or_create(user=request.user, listing=listing)
    elif exists:
        ListingLike.objects.filter(
            user=request.user,
            listing=listing,
        ).delete()

    listing.likes_total = listing.likes.count()

    if request.headers.get("HX-Request") == "true":
        response = render(
            request,
            "listings/_like_button.html",
            {
                "listing": listing,
                "is_liked": is_liked,
                "compact": request.POST.get("compact") == "1",
            },
        )
        if self_save_blocked:
            # static/js/flash.js shows this in the standard notification slot.
            # The header value stays ASCII; responses encode headers as Latin-1.
            response["X-Flash-Message"] = "You cannot save your own listing."
            response["X-Flash-Level"] = "error"
        return response

    if self_save_blocked:
        messages.error(request, "You cannot save your own listing.")

    return redirect(
        _safe_destination(
            request,
            reverse("listing_detail", args=[listing.public_id]),
        )
    )


@login_required
def liked_listings(request):
    """Listings the signed-in user saved, including sold-out ones."""

    listings = (
        Listing.objects.public()
        .filter(likes__user=request.user)
        .select_related("category", "farmer__profile")
        .prefetch_related("images")
        .annotate(
            # Explicit join, not an implicit one reused by ordering.
            liked_at=Subquery(
                ListingLike.objects.filter(
                    user=request.user,
                    listing=OuterRef("pk"),
                ).values("created_at")[:1]
            )
        )
        .order_by("-liked_at", "-id")
    )
    listings = with_likes_total(listings).annotate(
        # Every listing on this page is saved by the signed-in user.
        is_liked=Value(True, output_field=BooleanField())
    )
    page_obj = Paginator(listings, LISTINGS_PER_PAGE).get_page(
        request.GET.get("page")
    )

    # After a save toggle the saved page refetches this block, so the grid,
    # its pagination and the empty state stay server-rendered.
    template = (
        "listings/_saved_results.html"
        if request.headers.get("X-Saved-Fragment") == "1"
        else "listings/liked_listings.html"
    )

    return render(
        request,
        template,
        {
            "page_obj": page_obj,
            "listings": page_obj.object_list,
        },
    )


@farmer_required
def listing_create(request):
    if request.method == "POST":
        limit, window = settings.LISTING_CREATE_RATE
        if not allow_request(
            "listing-create",
            request.user.pk,
            limit=limit,
            window=window,
        ):
            return HttpResponse(
                "Too many new listings. Try again later.",
                status=429,
            )

        # Validate outside the lock; Pillow must not hold a row lock while it
        # decodes uploads. Limits are re-checked once the row is locked.
        form = ListingForm(request.POST, request.FILES)
        if form.is_valid():
            with transaction.atomic():
                # Serialize creations per farmer so two concurrent requests
                # cannot both pass the cap check and save.
                User.objects.select_for_update().get(pk=request.user.pk)
                limit_message = listing_limit_message(request.user)
                if limit_message:
                    messages.error(request, limit_message)
                    return redirect("my_listings")

                form.instance.farmer = request.user
                form.save()
                capture_barangay(request.user.profile, form.instance)
            notify_saved_search_matches(form.instance.pk)
            # The tag tells the dashboard to forget the on-device draft: the
            # only path that clears it is a create that actually succeeded.
            messages.success(
                request,
                "Your listing has been created.",
                extra_tags="listing-created",
            )
            return redirect("my_listings")
    else:
        limit_message = listing_limit_message(request.user)
        if limit_message:
            messages.error(request, limit_message)
            return redirect("my_listings")
        form = ListingForm()

    return render(
        request,
        "listings/listing_form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def listing_update(request, public_id):
    if request.method == "POST":
        listing = get_object_or_404(
            Listing,
            public_id=public_id,
            farmer=request.user,
        )
        # Validate uploads and text outside the lock, then recount the photos
        # against the locked row so concurrent edits cannot both remove one.
        form = ListingForm(request.POST, request.FILES, instance=listing)
        saved = False
        was_sold_out = False
        restocked_since = None
        if form.is_valid():
            with transaction.atomic():
                locked = Listing.objects.select_for_update().get(pk=listing.pk)
                was_sold_out = locked.status == Listing.Status.SOLD_OUT
                restocked_since = locked.sold_out_at or locked.updated_at
                error = photo_total_error(
                    locked.images.count(),
                    form.cleaned_data,
                    form.cleaned_data.get("status") or locked.status,
                )
                if error:
                    form.add_error("images", error)
                else:
                    form.save()
                    # A draft edited straight to active is that farmer's first
                    # published listing too, so the profile can still learn
                    # the barangay from it.
                    capture_barangay(request.user.profile, form.instance)
                    saved = True

        if saved:
            notify_saved_search_matches(listing.pk)
            # A sold-out listing edited straight back to active is a restock
            # too, and the savers hear about it the same way.
            if was_sold_out and listing.status == Listing.Status.ACTIVE:
                notify_listing_restocked(listing.pk, since=restocked_since)
            messages.success(request, "Your listing has been updated.")
            return redirect("my_listings")

        # ModelForm.construct_instance writes the submitted values onto
        # ``listing`` even when validation fails. Restore the stored row so
        # the page heading and sidebar show the saved title, not the rejected
        # one. The bound form keeps the user's input for the fields.
        listing.refresh_from_db()
    else:
        listing = get_object_or_404(
            Listing,
            public_id=public_id,
            farmer=request.user,
        )
        form = ListingForm(instance=listing)

    return render(
        request,
        "listings/listing_form.html",
        {"form": form, "listing": listing, "is_edit": True},
    )


@login_required
@require_http_methods(["GET", "POST"])
def listing_delete(request, public_id):
    listing = get_object_or_404(
        Listing,
        public_id=public_id,
        farmer=request.user,
    )

    if request.method == "POST":
        listing.delete()
        messages.success(request, "Your listing has been deleted.")
        return redirect("my_listings")

    return render(
        request,
        "listings/listing_confirm_delete.html",
        {"listing": listing},
    )


@login_required
@require_POST
def listing_status(request, public_id):
    """Flip one of the owner's listings between live states, or restore it.

    The dashboard action covers the states a farmer changes day to day;
    drafts and archived rows still go through the edit form, which owns the
    restock note and the photos.
    """

    # Owner-scoped lookup, not ``farmer_required``: a buyer who owns a listing
    # can still manage it, and anybody else gets a 404.
    listing = get_object_or_404(Listing, public_id=public_id, farmer=request.user)

    if listing.status == Listing.Status.ACTIVE:
        Listing.objects.filter(pk=listing.pk).mark_sold_out()
        messages.success(
            request,
            f"“{listing.title}” is sold out. Buyers see it as sold out but keep "
            "their saved listings.",
        )
    elif listing.status in (Listing.Status.SOLD_OUT, Listing.Status.EXPIRED):
        # Reopening publishes the amount the farmer types, so restoring a
        # sold-out listing never silently advertises a single unit.
        raw = (request.POST.get("stock_quantity") or "").strip()
        try:
            stock = Decimal(raw).quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            stock = None
        if stock is None or stock <= 0:
            messages.error(
                request,
                "Enter the amount you have in stock to put this listing back "
                "on the market.",
            )
            return redirect("my_listings")
        # The restore clears ``sold_out_at``, so the moment it sold out is
        # read first; the restock notice uses it to stay one per restock.
        sold_out_at = listing.sold_out_at or listing.updated_at
        Listing.objects.filter(pk=listing.pk).mark_active(stock)
        listing.refresh_from_db(fields=["stock_quantity"])
        notify_listing_restocked(listing.pk, since=sold_out_at)
        notify_saved_search_matches(listing.pk)
        stock = listing.stock_quantity.normalize()
        messages.success(
            request,
            f"“{listing.title}” is back on the market with {stock} "
            f"{listing.get_unit_display()} in stock.",
        )
    else:
        messages.error(
            request,
            "Only a live listing can be switched here. Use Edit to change a "
            "draft or an archived listing.",
        )

    return redirect("my_listings")


@login_required
def _saved_search_page(request, form=None):
    """The page's list, paginated, with the create form."""

    searches = request.user.saved_searches.select_related(
        "category"
    ).order_by("-created_at", "-id")
    page_obj = Paginator(searches, LISTINGS_PER_PAGE).get_page(
        request.GET.get("page")
    )
    return render(
        request,
        "listings/saved_searches.html",
        {
            "saved_searches": page_obj.object_list,
            "page_obj": page_obj,
            "form": form or SavedSearchForm(),
        },
    )


def saved_searches(request):
    """The signed-in visitor's alerts, with the form for adding another."""

    return _saved_search_page(request)


@login_required
@require_POST
def saved_search_create(request):
    """Store a filter set, or say it is already saved."""

    form = SavedSearchForm(request.POST)
    if not form.is_valid():
        return _saved_search_page(request, form=form)

    cleaned = form.cleaned_data
    duplicate = request.user.saved_searches.filter(
        query=cleaned["query"],
        category=cleaned["category"],
        condition=cleaned["condition"],
        pricing=cleaned["pricing"],
        location=cleaned["location"],
        min_price=cleaned["min_price"],
        max_price=cleaned["max_price"],
    ).exists()
    if duplicate:
        messages.info(request, "That search is already saved.")
    elif request.user.saved_searches.count() >= SavedSearch.MAX_PER_USER:
        messages.error(
            request,
            f"You can keep at most {SavedSearch.MAX_PER_USER} saved searches. "
            "Remove one before adding another.",
        )
        return redirect("saved_searches")
    else:
        search = form.save(commit=False)
        search.user = request.user
        search.save()
        messages.success(
            request,
            "Search saved. We will tell you when a new listing matches it.",
        )
    return redirect("saved_searches")


@login_required
@require_POST
def saved_search_delete(request, pk):
    search = get_object_or_404(SavedSearch, pk=pk, user=request.user)
    search.delete()
    messages.success(request, "Saved search removed.")
    return redirect("saved_searches")


@farmer_required
@login_required
def my_listings(request):
    listings = (
        request.user.listings.select_related("category")
        .prefetch_related("images")
        .order_by("-created_at", "-id")
    )
    listings = with_likes_total(listings)
    page_obj = Paginator(listings, LISTINGS_PER_PAGE).get_page(
        request.GET.get("page")
    )

    return render(
        request,
        "listings/my_listings.html",
        {
            "page_obj": page_obj,
            "listings": page_obj.object_list,
        },
    )
