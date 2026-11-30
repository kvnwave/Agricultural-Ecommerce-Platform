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

MIN_FUZZY_TOKEN_LENGTH = 3
FUZZY_RATIO = 0.8

EXACT_WORD = 100
WORD_PREFIX = 90
SUBSTRING = 70
TYPO_CEILING = 60


def normalize(text):
    """Casefold and strip accents so "Piña" and "pina" are the same word."""

    decomposed = unicodedata.normalize("NFKD", text or "")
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


def _word_score(token, word):
    """Score one token against one word of a candidate, best match wins."""

    if word == token:
        return EXACT_WORD
    if word.startswith(token):
        # Prefer the closest completion: "mang" ranks "Mango" above "Mangosteen".
        return max(WORD_PREFIX - (len(word) - len(token)), SUBSTRING)
    if token in word:
        return SUBSTRING
    if len(token) < MIN_FUZZY_TOKEN_LENGTH:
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
        best = max((_word_score(token, word) for word in words), default=0)
        if best == 0:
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
