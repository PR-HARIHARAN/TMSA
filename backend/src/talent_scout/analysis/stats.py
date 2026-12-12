"""Deterministic MarketStats computation from postings and batch extractions."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from statistics import median

from talent_scout.analysis.relevance import score_title_relevance
from talent_scout.analysis.salary import compute_salary_stats
from talent_scout.analysis.skills import aggregate_skills, extract_skills_deterministic
from talent_scout.models.analysis import BatchAnalysis, MarketStats, PostingExtraction
from talent_scout.models.posting import Posting


def _parse_age_days(created: str, now: datetime) -> float | None:
    if not created.strip():
        return None
    try:
        dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return max(0.0, (now - dt).total_seconds() / 86400.0)
    except ValueError:
        return None


def compute_market_stats(
    *,
    postings: list[Posting],
    batch_results: list[BatchAnalysis],
    title_variants: list[str],
    now: datetime | None = None,
) -> MarketStats:
    """Compute all numeric MarketStats deterministically from stored postings."""
    ref_now = now or datetime.now(UTC)

    extractions_by_id: dict[str, PostingExtraction] = {}
    batches_total = len(batch_results)
    batches_succeeded = sum(1 for b in batch_results if not b.failed)
    batches_failed = sum(1 for b in batch_results if b.failed)

    for batch in batch_results:
        if batch.failed:
            continue
        for ext in batch.extractions:
            extractions_by_id[ext.posting_id] = ext

    relevant_postings: list[Posting] = []
    posting_skills: list[tuple[str, list[str]]] = []

    for posting in postings:
        maybe_ext = extractions_by_id.get(posting.id)
        if maybe_ext is not None:
            is_rel = maybe_ext.relevant
            skills = maybe_ext.skills
        else:
            # Deterministic fallback when batch failed or was skipped
            is_rel = score_title_relevance(posting.title, title_variants) >= 0.55
            skills = extract_skills_deterministic(f"{posting.title} {posting.description_snippet}")

        if is_rel:
            relevant_postings.append(posting)
            posting_skills.append((posting.id, skills))

    salary_summary = compute_salary_stats(relevant_postings)
    top_skills, skill_evidence = aggregate_skills(posting_skills)

    employer_counts = Counter(p.company.strip() for p in relevant_postings if p.company.strip())
    top_employers = sorted(employer_counts.items(), key=lambda x: (-x[1], x[0]))[:10]
    title_counts = Counter(p.title.strip() for p in relevant_postings if p.title.strip())
    top_titles = sorted(title_counts.items(), key=lambda x: (-x[1], x[0]))[:10]

    ages = [
        age for p in relevant_postings if (age := _parse_age_days(p.created, ref_now)) is not None
    ]
    median_age_days = round(median(ages), 1) if ages else None

    return MarketStats(
        total_fetched=len(postings),
        total_relevant=len(relevant_postings),
        disclosed_salary_count=salary_summary.disclosed_count,
        disclosure_share=salary_summary.disclosure_share,
        salary_median=salary_summary.median,
        salary_q1=salary_summary.q1,
        salary_q3=salary_summary.q3,
        currency=salary_summary.currency,
        top_skills=top_skills[:15],
        top_employers=top_employers,
        top_titles=top_titles,
        median_age_days=median_age_days,
        batches_total=batches_total,
        batches_succeeded=batches_succeeded,
        batches_failed=batches_failed,
        outliers_trimmed=salary_summary.outliers_trimmed,
        salary_converted_share=salary_summary.converted_share,
        salary_assumptions=salary_summary.assumptions,
        relevant_ids=[p.id for p in relevant_postings],
        salary_evidence_ids=salary_summary.evidence_ids,
        skill_evidence_ids=skill_evidence,
    )
