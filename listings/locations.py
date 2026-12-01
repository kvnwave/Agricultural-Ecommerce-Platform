"""Typo-tolerant lookup of Philippine places for the listing location field.

The data is the PSA PSGC hierarchy held in ``PhilippinePlace`` and loaded by
``python manage.py import_psgc``. Matching follows ``listings/search.py``:
every query token must match the place's name or one of its parents, prefix
matches outrank substrings, and one edit is tolerated once a token is long
enough. The extra step here is the *compact* form -- names with spaces and
punctuation removed -- so "marketview" finds "Market View", which is the
query that the old OpenStreetMap lookup could never answer.
"""

from difflib import SequenceMatcher

from django.core.cache import cache
from django.db.models import Case, IntegerField, Q, Value, When

from .models import PhilippinePlace
from .search import (
    FUZZY_RATIO,
    MIN_FUZZY_TOKEN_LENGTH,
    TYPO_CEILING,
    compact,
    score,
    tokenize,
)

SUGGESTION_LIMIT = 8
# The database prefilter is deliberately wider than the final match so the
# typo tolerance still sees candidates; scoring then runs in Python over this
# bounded window, the same shape as browse's typo fallback.
CANDIDATE_LIMIT = 2000
# Only the first few characters of a token reach the SQL LIKE, so a spelling
# mistake later in a word still lands in the candidate window ("ibabng" still
# finds "Ibabang").
PREFILTER_PREFIX_LENGTH = 4
MIN_PREFILTER_TOKEN_LENGTH = 2
CACHE_SECONDS = 60 * 60
# ``Listing.meetup_location`` is a char(255); a suggestion must fit it.
LABEL_MAX_LENGTH = 255

COMPACT_EXACT = 100
COMPACT_PREFIX = 95
# A token that only matches the parent chain is still a real match, but it
# should sit behind a place whose own name matches.
PARENT_PENALTY = 0.9


def _name_score(token, place):
    """How well one token names ``place``, including run-together spellings."""

    best = score([token], place.name)
    key = compact(token)
    if not key:
        return best
    if place.name_compact == key:
        best = max(best, COMPACT_EXACT)
    elif place.name_compact.startswith(key):
        best = max(best, COMPACT_PREFIX)
    elif len(key) >= MIN_FUZZY_TOKEN_LENGTH:
        # A typo inside a run-together spelling ("markettview") is invisible
        # to the word scorer above, because the name's words are "market"
        # and "view". Compare the compact forms instead.
        ratio = SequenceMatcher(None, key, place.name_compact).ratio()
        if ratio >= FUZZY_RATIO:
            best = max(best, int(ratio * TYPO_CEILING))
    return best


def _parent_score(token, place):
    """How well one token matches the city, province, or region above."""

    return score([token], place.parent_label)


def _place_score(tokens, place):
    """Average token score; zero when any token matches nothing at all.

    All tokens must match, mirroring the AND semantics of browse search, so
    "marketview lucena" narrows to Lucena's barangay instead of widening.
    """

    if not tokens:
        return 0

    total = 0
    for token in tokens:
        best = max(
            _name_score(token, place),
            int(_parent_score(token, place) * PARENT_PENALTY),
        )
        if not best:
            return 0
        total += best
    return total // len(tokens)


def _candidates(tokens, require_coordinates=False):
    """Rows worth scoring, newest lookup capped by ``CANDIDATE_LIMIT``."""

    filters = Q()
    for token in tokens:
        key = compact(token)
        if len(key) < MIN_PREFILTER_TOKEN_LENGTH:
            continue
        filters &= Q(search_compact__contains=key[:PREFILTER_PREFIX_LENGTH])
    if not filters:
        return []

    priority = Case(
        *[
            When(level=level, then=Value(index))
            for level, index in PhilippinePlace.LEVEL_PRIORITY.items()
        ],
        default=Value(len(PhilippinePlace.LEVEL_PRIORITY)),
        output_field=IntegerField(),
    )
    rows = PhilippinePlace.objects.filter(filters)
    if require_coordinates:
        # The nearby-markets lookup measures distance from the place, so a row
        # without a centroid cannot anchor it.
        rows = rows.filter(latitude__isnull=False, longitude__isnull=False)
    # Broader areas enter the window first so a truncated scan still contains
    # the cities and provinces a farmer is most likely to mean.
    return list(
        rows.order_by(priority, "name").only(
            "psgc_code",
            "name",
            "name_compact",
            "level",
            "city_name",
            "province_name",
            "region_name",
            "latitude",
            "longitude",
        )[:CANDIDATE_LIMIT]
    )


def _serialize(place):
    return {
        "label": place.label[:LABEL_MAX_LENGTH],
        "name": place.name,
        "parent": place.parent_label,
        "kind": place.level,
    }


def resolve_location(value):
    """Return the place a typed location value means, or ``None``.

    The listing form stores ``PhilippinePlace.label`` ("Market View, Lucena
    City, Quezon"), so an exact label wins without scoring. Anything else goes
    through the same prefix, compact, and typo ranking as the suggestion list,
    restricted to places that carry a centroid, because the caller measures
    distance from it.
    """

    return match_place(value, require_coordinates=True)


def match_location(value):
    """The place a typed location names, or ``None``.

    Same ranking as ``resolve_location`` without the centroid requirement:
    browse only compares the canonical name against a stored label, and plenty
    of barangays have no coordinates.
    """

    return match_place(value, require_coordinates=False)


def match_place(value, require_coordinates):
    """Score every candidate for ``value`` and return the best place."""

    text = " ".join((value or "").split())[:LABEL_MAX_LENGTH]
    tokens = tokenize(text)
    if not tokens:
        return None

    candidates = _candidates(tokens, require_coordinates=require_coordinates)
    if not candidates:
        return None

    key = compact(text)
    for place in candidates:
        if compact(place.label) == key:
            return place

    scored = []
    for place in candidates:
        place_score = _place_score(tokens, place)
        if place_score:
            scored.append((place_score, place))
    if not scored:
        return None

    leading_key = compact(tokens[0])
    scored.sort(
        key=lambda item: (
            -item[0],
            0 if item[1].name_compact.startswith(leading_key) else 1,
            item[1].level_priority,
            len(item[1].label),
            item[1].label,
        )
    )
    return scored[0][1]


def suggest_locations(query):
    """Return at most eight place suggestions for ``query``, best first."""

    tokens = tokenize(query)
    if not tokens:
        return []

    cache_key = "location-suggest:" + compact(query)[:100]
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    scored = []
    for place in _candidates(tokens):
        value = _place_score(tokens, place)
        if value:
            scored.append((value, place))

    # "Lucena" must find Lucena City before New Lucena: both match the word
    # exactly, so a name that *starts* with what was typed wins the tie.
    leading_key = compact(tokens[0])
    scored.sort(
        key=lambda item: (
            -item[0],
            0 if item[1].name_compact.startswith(leading_key) else 1,
            item[1].level_priority,
            len(item[1].label),
            item[1].label,
        )
    )
    results = [_serialize(place) for _, place in scored[:SUGGESTION_LIMIT]]
    cache.set(cache_key, results, CACHE_SECONDS)
    return results


__all__ = [
    "resolve_location",
    "suggest_locations",
    "SUGGESTION_LIMIT",
    "LABEL_MAX_LENGTH",
]
