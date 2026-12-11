"""Deterministic title-match relevance scoring for sufficiency checks."""

from __future__ import annotations

import re

from rapidfuzz import fuzz

from talent_scout.models.posting import Posting

_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")


def _clean_title(text: str) -> str:
    return " ".join(_NON_ALNUM_RE.sub(" ", text.lower()).split())


def score_title_relevance(title: str, title_variants: list[str]) -> float:
    """Return a [0, 1] relevance score comparing a posting title against target variants."""
    cleaned_title = _clean_title(title)
    if not cleaned_title or not title_variants:
        return 0.0

    best = 0.0
    for variant in title_variants:
        cleaned_variant = _clean_title(variant)
        if not cleaned_variant:
            continue
        if cleaned_variant in cleaned_title:
            return 1.0
        token_score = fuzz.token_set_ratio(cleaned_variant, cleaned_title) / 100.0
        if token_score > best:
            best = token_score
    return best


def filter_relevant_postings(
    postings: list[Posting],
    title_variants: list[str],
    *,
    threshold: float = 0.55,
) -> list[Posting]:
    """Filter postings meeting the deterministic title-relevance threshold."""
    return [p for p in postings if score_title_relevance(p.title, title_variants) >= threshold]
