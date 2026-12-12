"""Deterministic salary normalization, unit conversion, and outlier trimming."""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median, quantiles
from typing import Literal

from talent_scout.models.posting import Posting

# Annualization assumptions
WORKING_HOURS_PER_YEAR = 2080
WORKING_DAYS_PER_YEAR = 250
MONTHS_PER_YEAR = 12
QUANTILE_METHOD: Literal["inclusive", "exclusive"] = (
    "inclusive"  # Pinned to match numpy.percentile default interpolation
)

# Currency-aware sanity bounds (annualized)
_SANITY_BOUNDS: dict[str, tuple[float, float]] = {
    "GBP": (12_000.0, 500_000.0),
    "USD": (15_000.0, 800_000.0),
    "INR": (120_000.0, 20_000_000.0),
    "EUR": (12_000.0, 500_000.0),
}


@dataclass
class SalarySummary:
    """Computed deterministic compensation statistics."""

    disclosed_count: int = 0
    disclosure_share: float = 0.0
    median: float | None = None
    q1: float | None = None
    q3: float | None = None
    currency: str = ""
    outliers_trimmed: int = 0
    converted_share: float = 0.0
    assumptions: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)


def normalize_to_annual(
    amount: float,
    *,
    currency: str,
    description_snippet: str = "",
) -> tuple[float, bool, str | None]:
    """Normalize a raw salary figure to annual pay.

    Returns (annual_amount, was_converted, assumption_note).
    """
    if amount <= 0:
        return amount, False, None

    desc_lower = description_snippet.lower()
    curr = currency.upper() or "USD"

    # Explicit or magnitude-based hourly rate
    if (
        "per hour" in desc_lower
        or "/hr" in desc_lower
        or "/hour" in desc_lower
        or (curr != "INR" and amount <= 200)
    ):
        return (
            round(amount * WORKING_HOURS_PER_YEAR, 2),
            True,
            f"Converted hourly rate ({amount:g}) x {WORKING_HOURS_PER_YEAR} hrs/yr",
        )

    # Explicit or magnitude-based daily rate (common in UK/EU contracting)
    if (
        "per day" in desc_lower
        or "/day" in desc_lower
        or "day rate" in desc_lower
        or (curr in {"GBP", "USD", "EUR"} and 200 < amount <= 2_500)
    ):
        return (
            round(amount * WORKING_DAYS_PER_YEAR, 2),
            True,
            f"Converted day rate ({amount:g}) x {WORKING_DAYS_PER_YEAR} days/yr",
        )

    # Monthly rate
    if (
        "per month" in desc_lower
        or "/month" in desc_lower
        or "p.m." in desc_lower
        or (curr != "INR" and 2_500 < amount < 10_000)
        or (curr == "INR" and 5_000 <= amount < 120_000)
    ):
        return (
            round(amount * MONTHS_PER_YEAR, 2),
            True,
            f"Converted monthly rate ({amount:g}) x {MONTHS_PER_YEAR} mos/yr",
        )

    return round(amount, 2), False, None


def _quartiles_inclusive(values: list[float]) -> tuple[float, float]:
    """Compute (Q1, Q3) using the pinned inclusive quantile method."""
    if len(values) < 4:
        return round(min(values), 2), round(max(values), 2)
    qs = quantiles(values, n=4, method=QUANTILE_METHOD)
    return round(qs[0], 2), round(qs[2], 2)


def compute_salary_stats(postings: list[Posting]) -> SalarySummary:
    """Compute compensation stats from non-predicted advertised salaries only."""
    if not postings:
        return SalarySummary()

    currency = next((p.currency for p in postings if p.currency), "")
    bounds = _SANITY_BOUNDS.get(currency.upper(), (10_000.0, 2_000_000.0))

    raw_points: list[tuple[str, float, bool]] = []
    assumptions: list[str] = []

    for posting in postings:
        if posting.salary_is_predicted:
            continue
        vals = [v for v in (posting.salary_min, posting.salary_max) if v is not None and v > 0]
        if not vals:
            continue
        midpoint = sum(vals) / len(vals)
        annual, converted, note = normalize_to_annual(
            midpoint,
            currency=posting.currency or currency,
            description_snippet=posting.description_snippet,
        )
        if annual < bounds[0] or annual > bounds[1]:
            continue
        raw_points.append((posting.id, annual, converted))
        if note and len(assumptions) < 10:
            assumptions.append(note)

    disclosed_count = len(raw_points)
    disclosure_share = round(disclosed_count / len(postings), 4)
    if not raw_points:
        return SalarySummary(
            disclosed_count=0,
            disclosure_share=0.0,
            currency=currency,
        )

    # IQR outlier trimming when enough points exist (>= 8)
    values = [pt[1] for pt in raw_points]
    outliers_trimmed = 0
    if len(values) >= 8:
        q1_raw, q3_raw = _quartiles_inclusive(values)
        iqr = q3_raw - q1_raw
        low_fence = q1_raw - 1.5 * iqr
        high_fence = q3_raw + 1.5 * iqr
        filtered = [pt for pt in raw_points if low_fence <= pt[1] <= high_fence]
        outliers_trimmed = len(raw_points) - len(filtered)
        if filtered:
            raw_points = filtered
            values = [pt[1] for pt in raw_points]

    med = round(median(values), 2)
    q1, q3 = _quartiles_inclusive(values)

    converted_count = sum(1 for _, _, conv in raw_points if conv)
    converted_share = round(converted_count / len(raw_points), 4)

    return SalarySummary(
        disclosed_count=disclosed_count,
        disclosure_share=disclosure_share,
        median=med,
        q1=q1,
        q3=q3,
        currency=currency,
        outliers_trimmed=outliers_trimmed,
        converted_share=converted_share,
        assumptions=assumptions,
        evidence_ids=[pt[0] for pt in raw_points],
    )
