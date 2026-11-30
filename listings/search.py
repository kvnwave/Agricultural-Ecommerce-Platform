"""Portable fuzzy matching for marketplace search.

The browse view filters in the ORM first: one ``icontains`` per word across
title, description, category and seller display name. That is exact enough
for the common case and uses the database for the heavy lifting.

This module is the typo-tolerant fallback and the ranking behind the
suggestion dropdown. It compares whole words instead of raw substrings so
"mang" ranks "Mango" and "Mangosteen" above an unrelated word that merely
contains the letters. A token must be at least ``MIN_FUZZY_TOKEN_LENGTH``
characters before one edit is tolerated, otherwise "a" would match
everything.
"""

import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache

MIN_FUZZY_TOKEN_LENGTH = 3
FUZZY_RATIO = 0.8

EXACT_WORD = 100
WORD_PREFIX = 90
SUBSTRING = 70
TYPO_CEILING = 60


def normalize(text):
    """Casefold and strip accents so "Piña" and "pina" are the same word."""

    text = text or ""
    # ASCII has no compatibility decomposition or combining marks, so NFKD and
    # the per-character filter would only copy the string. Almost every search
    # and listing text is ASCII; this keeps the typo fallback off that path.
    if text.isascii():
        return " ".join(text.casefold().split())

    decomposed = unicodedata.normalize("NFKD", text)
    without_accents = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    return " ".join(without_accents.casefold().split())


def tokenize(query):
    """Split a query into normalized tokens; drops empty input."""

    return normalize(query).split()


def compact(text):
    """Normalized text with every non-alphanumeric character removed.

    Place names are written both ways in the wild: "Market View" on the PSGC
    list, "Marketview" as people type it. Comparing compact forms makes those
    the same string without loosening the word-based scoring elsewhere.
    """

    return "".join(
        character for character in normalize(text) if character.isalnum()
    )


@lru_cache(maxsize=50_000)
def _word_score(token, word):
    """Score one token against one word of a candidate, best match wins.

    Cached because the typo fallback compares one token against a thousand
    listings' worth of text, where words such as "fresh" or "harvest" repeat
    constantly; the function is pure, so the cache only skips recomputation.
    """

    if word == token:
        return EXACT_WORD
    if word.startswith(token):
        # Prefer the closest completion: "mang" ranks "Mango" above "Mangosteen".
        return max(WORD_PREFIX - (len(word) - len(token)), SUBSTRING)
    if token in word:
        return SUBSTRING
    if len(token) < MIN_FUZZY_TOKEN_LENGTH:
        return 0
    # SequenceMatcher's ratio is at most 2 * min / (len(a) + len(b)) (its own
    # ``real_quick_ratio``), so a pair whose lengths cannot reach FUZZY_RATIO
    # is rejected before the quadratic matcher is built. Skipping only pairs
    # that provably score zero keeps the ranking identical.
    shorter, longer = sorted((len(token), len(word)))
    # An exact-boundary pair (2 * shorter / total == FUZZY_RATIO) must still be
    # scored, so the guard only fires clearly below the threshold.
    if 2 * shorter < FUZZY_RATIO * (shorter + longer) - 1e-9:
        return 0
    ratio = SequenceMatcher(None, token, word).ratio()
    if ratio < FUZZY_RATIO:
        return 0
    return int(ratio * TYPO_CEILING)


def score(tokens, text):
    """Score ``text`` against every token; zero when any token is unmatched.

    All tokens must match, mirroring the AND semantics of the ORM search, so
    an extra word narrows the result instead of widening it.
    """

    if not tokens:
        return 0
    words = normalize(text).split()
    if not words:
        return 0

    total = 0
    for token in tokens:
        best = 0
        for word in words:
            best = max(best, _word_score(token, word))
            if best == EXACT_WORD:
                # Nothing else can score higher, so the rest of the candidate
                # need not be read. EXACT_WORD is the maximum every branch of
                # ``_word_score`` can return.
                break
        if not best:
            return 0
        total += best
    return total // len(tokens)


def is_prefix_match(tokens, text):
    """Whether every token starts a word of ``text`` (an exact word too).

    Suggestions use this to prefer what the visitor is literally typing: for
    "mang" the list is Mango and Mangosteen, not every word that merely
    contains those letters (Alimango, Lamang-loob).
    """

    if not tokens:
        return False
    words = normalize(text).split()
    return all(
        any(word == token or word.startswith(token) for word in words)
        for token in tokens
    )
