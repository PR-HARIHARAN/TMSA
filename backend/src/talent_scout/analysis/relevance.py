"""Deterministic title-match relevance scoring for sufficiency checks."""

from __future__ import annotations

import re

from rapidfuzz import fuzz

from talent_scout.models.posting import Posting

_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")

_GENERIC_TITLE_TOKENS: frozenset[str] = frozenset(
    {
        "senior",
        "sr",
        "junior",
        "jr",
        "lead",
        "staff",
        "principal",
        "associate",
        "assistant",
        "mid",
        "entry",
        "level",
        "intern",
        "trainee",
        "engineer",
        "developer",
        "programmer",
        "analyst",
        "manager",
        "specialist",
        "consultant",
        "coordinator",
        "architect",
        "director",
        "officer",
        "executive",
        "head",
        "vp",
        "chief",
        "i",
        "ii",
        "iii",
        "iv",
    }
)


def _clean_title(text: str) -> str:
    return " ".join(_NON_ALNUM_RE.sub(" ", text.lower()).split())


def _has_core_discipline_overlap(core_tokens: list[str], title_tokens: list[str]) -> bool:
    for ct in core_tokens:
        for tt in title_tokens:
            if ct == tt:
                return True
            if len(ct) >= 4 and len(tt) >= 4 and (ct.startswith(tt[:4]) or tt.startswith(ct[:4])):
                return True
            if fuzz.ratio(ct, tt) >= 82.0:
                return True
    return False


def score_title_relevance(title: str, title_variants: list[str]) -> float:
    """Return a [0, 1] relevance score comparing a posting title against target variants."""
    cleaned_title = _clean_title(title)
    if not cleaned_title or not title_variants:
        return 0.0

    title_tokens = cleaned_title.split()
    best = 0.0
    for variant in title_variants:
        cleaned_variant = _clean_title(variant)
        if not cleaned_variant:
            continue
        if cleaned_variant in cleaned_title:
            return 1.0
        token_score = fuzz.token_set_ratio(cleaned_variant, cleaned_title) / 100.0
        core_tokens = [t for t in cleaned_variant.split() if t not in _GENERIC_TITLE_TOKENS]
        if core_tokens and not _has_core_discipline_overlap(core_tokens, title_tokens):
            token_score *= 0.45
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
