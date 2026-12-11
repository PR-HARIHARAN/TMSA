"""Posting normalization and content-fingerprint deduplication."""

from __future__ import annotations

import hashlib
import re

from talent_scout.models.posting import Posting

_WS_RE = re.compile(r"\s+")


def _norm_text(value: str) -> str:
    return _WS_RE.sub(" ", value.strip().lower())


def compute_posting_fingerprint(
    *,
    title: str,
    company: str,
    location: str,
    description_snippet: str,
) -> str:
    """Compute a deterministic fingerprint to catch reposted jobs across IDs."""
    snippet_hash = hashlib.sha256(
        _norm_text(description_snippet)[:200].encode("utf-8")
    ).hexdigest()[:16]
    raw = "|".join(
        [
            _norm_text(title),
            _norm_text(company),
            _norm_text(location),
            snippet_hash,
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def dedupe_postings(postings: list[Posting]) -> tuple[list[Posting], int]:
    """Deduplicate postings by Adzuna ID then fingerprint; returns (unique, removed_count)."""
    unique: list[Posting] = []
    seen_ids: set[str] = set()
    seen_fps: set[str] = set()

    for posting in postings:
        if posting.id in seen_ids:
            continue
        if posting.fingerprint and posting.fingerprint in seen_fps:
            continue
        seen_ids.add(posting.id)
        if posting.fingerprint:
            seen_fps.add(posting.fingerprint)
        unique.append(posting)

    return unique, len(postings) - len(unique)
