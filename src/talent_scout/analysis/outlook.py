"""Deterministic hiring outlook scoring from computed MarketStats signals."""

from __future__ import annotations

from dataclasses import dataclass

from talent_scout.models.analysis import MarketStats
from talent_scout.models.brief import HiringOutlook


@dataclass(frozen=True)
class OutlookAssessment:
    """Deterministic hiring outlook and supporting signal summary."""

    outlook: HiringOutlook
    score: int
    signals: list[str]
    default_reason: str


def compute_hiring_outlook(stats: MarketStats) -> OutlookAssessment:
    """Score hiring outlook deterministically from demand-side MarketStats signals.

    Higher score = easier / more favourable for hiring; lower score = harder to fill.
    """
    score = 0
    signals: list[str] = []

    # 1. Relevant posting volume
    if stats.total_relevant >= 50:
        score += 2
        signals.append(f"strong volume ({stats.total_relevant} relevant postings)")
    elif stats.total_relevant >= 15:
        score += 1
        signals.append(f"moderate volume ({stats.total_relevant} relevant postings)")
    else:
        score -= 2
        signals.append(f"thin posting volume ({stats.total_relevant} relevant postings)")

    # 2. Employer diversity / concentration
    employer_count = len(stats.top_employers)
    top_share = (
        (stats.top_employers[0][1] / stats.total_relevant)
        if stats.top_employers and stats.total_relevant > 0
        else 0.0
    )
    if employer_count >= 5 and top_share < 0.35:
        score += 1
        signals.append(f"broad employer spread ({employer_count}+ active employers)")
    elif top_share >= 0.5 and stats.total_relevant > 0:
        score -= 1
        signals.append(f"concentrated demand (top employer holds {top_share:.0%} of postings)")

    # 3. Posting age (older median age suggests roles stay open longer)
    if stats.median_age_days is not None:
        if stats.median_age_days <= 14:
            score += 1
            signals.append(f"fresh listings (median age {stats.median_age_days:.1f} days)")
        elif stats.median_age_days >= 25:
            score -= 1
            signals.append(f"aging listings (median age {stats.median_age_days:.1f} days)")

    # 4. Salary disclosure transparency
    if stats.disclosure_share >= 0.5:
        score += 1
        signals.append(f"high pay transparency ({stats.disclosure_share:.0%} disclosed)")
    elif stats.disclosure_share < 0.2:
        score -= 1
        signals.append(f"low pay transparency ({stats.disclosure_share:.0%} disclosed)")

    if score >= 3:
        outlook: HiringOutlook = "Favourable"
    elif score >= 0:
        outlook = "Competitive"
    else:
        outlook = "Hard to fill"

    default_reason = (
        f"Outlook is {outlook} based on demand-side signals: " + "; ".join(signals) + "."
    )
    return OutlookAssessment(
        outlook=outlook,
        score=score,
        signals=signals,
        default_reason=default_reason,
    )
