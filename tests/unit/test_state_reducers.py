"""Unit tests for state reducers and persistence factory."""

from __future__ import annotations

import pytest

from talent_scout.models.posting import Posting
from talent_scout.persistence import build_checkpointer
from talent_scout.state import merge_postings


def test_merge_postings_dedupes_by_id_and_fingerprint() -> None:
    p1 = Posting(id="1", title="Data Analyst", company="Acme", fingerprint="fp-a")
    p1_dup_id = Posting(id="1", title="Data Analyst", company="Acme", fingerprint="fp-other")
    p2_dup_fp = Posting(id="2", title="Data Analyst", company="Acme", fingerprint="fp-a")
    p3 = Posting(id="3", title="Senior Data Analyst", company="Beta", fingerprint="fp-b")

    merged = merge_postings([p1], [p1_dup_id, p2_dup_fp, p3])
    assert [p.id for p in merged] == ["1", "3"]


def test_build_checkpointer_rejects_unknown_backend() -> None:
    with pytest.raises(ValueError, match="Unsupported checkpointer backend"):
        build_checkpointer("unknown")


def test_build_checkpointer_supabase_requires_credentials() -> None:
    with pytest.raises(ValueError, match="SUPABASE_URL"):
        build_checkpointer("supabase")
