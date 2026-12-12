"""Unit and property tests for salary normalization, skill aliases, and MarketStats."""

from __future__ import annotations

from datetime import UTC, datetime

from hypothesis import given
from hypothesis import strategies as st

from talent_scout.analysis.salary import (
    WORKING_HOURS_PER_YEAR,
    compute_salary_stats,
    normalize_to_annual,
)
from talent_scout.analysis.skills import aggregate_skills, canonicalize_skill
from talent_scout.analysis.stats import compute_market_stats
from talent_scout.models.analysis import BatchAnalysis, PostingExtraction
from talent_scout.models.posting import Posting


def _posting(
    pid: str,
    *,
    sal_min: float | None = None,
    sal_max: float | None = None,
    predicted: bool = False,
    currency: str = "GBP",
    company: str = "Acme",
    snippet: str = "Python SQL Tableau",
) -> Posting:
    return Posting(
        id=pid,
        title="Data Analyst",
        company=company,
        location="London",
        country="gb",
        currency=currency,
        salary_min=sal_min,
        salary_max=sal_max,
        salary_is_predicted=predicted,
        description_snippet=snippet,
        created="2026-12-01T00:00:00Z",
    )


def test_salary_excludes_predicted_and_handles_no_salary() -> None:
    postings = [
        _posting("1", sal_min=50_000, sal_max=60_000, predicted=False),
        _posting("2", sal_min=90_000, sal_max=90_000, predicted=True),
        _posting("3", sal_min=None, sal_max=None, predicted=False),
    ]
    summary = compute_salary_stats(postings)
    assert summary.disclosed_count == 1
    assert summary.disclosure_share == round(1 / 3, 4)
    assert summary.median == 55_000.0


def test_hourly_to_annual_conversion_records_assumption() -> None:
    annual, converted, note = normalize_to_annual(
        30.0, currency="GBP", description_snippet="£30 per hour"
    )
    assert converted is True
    assert annual == 30.0 * WORKING_HOURS_PER_YEAR
    assert note is not None and "hourly" in note.lower()


@given(
    st.lists(
        st.sampled_from(["Python", "python3", "py", "PostgreSQL", "postgres"]),
        min_size=1,
        max_size=8,
    )
)
def test_property_once_per_posting_and_alias_merge(raw_skills: list[str]) -> None:
    ranked, evidence = aggregate_skills([("post-1", raw_skills)])
    for skill, count in ranked:
        assert count == 1
        assert evidence[skill] == ["post-1"]


def test_canonicalize_skill_merges_aliases_and_fuzzy() -> None:
    assert canonicalize_skill("postgres") == "PostgreSQL"
    assert canonicalize_skill("js") == "JavaScript"
    assert canonicalize_skill("PowerBI") == "Power BI"


def test_compute_market_stats_merges_batches_and_computes_age() -> None:
    postings = [
        _posting("1", sal_min=50_000, sal_max=60_000, company="Bank A"),
        _posting("2", sal_min=70_000, sal_max=80_000, company="Bank A"),
        _posting("3", sal_min=None, sal_max=None, company="Bank B"),
    ]
    batches = [
        BatchAnalysis(
            batch_index=0,
            extractions=[
                PostingExtraction(posting_id="1", relevant=True, skills=["py", "SQL"]),
                PostingExtraction(posting_id="2", relevant=True, skills=["Python 3", "postgres"]),
                PostingExtraction(posting_id="3", relevant=False, irrelevance_reason="Off-topic"),
            ],
        )
    ]
    now = datetime(2026, 12, 11, tzinfo=UTC)
    stats = compute_market_stats(
        postings=postings,
        batch_results=batches,
        title_variants=["Data Analyst"],
        now=now,
    )
    assert stats.total_fetched == 3
    assert stats.total_relevant == 2
    assert stats.disclosed_salary_count == 2
    assert stats.salary_median == 65_000.0
    assert stats.top_skills[0] == ("Python", 2)
    assert stats.top_employers == [("Bank A", 2)]
    assert stats.median_age_days == 10.0


def test_inclusive_quartiles_match_pinned_method() -> None:
    postings = [
        _posting("A", sal_min=600_000, sal_max=800_000, currency="INR"),
        _posting("B", sal_min=800_000, sal_max=1_000_000, currency="INR"),
        _posting("C", sal_min=500_000, sal_max=700_000, currency="INR"),
        _posting("F", sal_min=60_000, sal_max=60_000, currency="INR", snippet="60,000/month"),
        _posting("G", sal_min=1_200_000, sal_max=1_600_000, currency="INR"),
    ]
    summary = compute_salary_stats(postings)
    assert summary.median == 720_000.0
    assert summary.q1 == 700_000.0
    assert summary.q3 == 900_000.0
