"""Deterministic confidence scoring and downgrade rules."""

from __future__ import annotations

from dataclasses import dataclass

from talent_scout.models.analysis import MarketStats
from talent_scout.models.brief import ConfidenceLevel

_LEVELS: tuple[ConfidenceLevel, ...] = ("Low", "Medium", "High")


@dataclass(frozen=True)
class ConfidenceThresholds:
    """Configurable thresholds for insight confidence classification."""

    demand_high: int = 50
    demand_medium: int = 15
    comp_high: int = 30
    comp_medium: int = 10
    comp_max_dispersion: float = 1.5
    skill_high: int = 30
    skill_medium: int = 10
    converted_share_downgrade: float = 0.25


def downgrade_confidence(level: ConfidenceLevel, steps: int = 1) -> ConfidenceLevel:
    """Downgrade a confidence level by `steps`, floored at Low."""
    idx = _LEVELS.index(level)
    return _LEVELS[max(0, idx - steps)]


def _apply_downgrades(
    base: ConfidenceLevel,
    *,
    any_batch_failed: bool,
    was_broadened: bool,
    snippets_only: bool,
    high_conversion_share: bool = False,
) -> ConfidenceLevel:
    should_downgrade = any_batch_failed or was_broadened or snippets_only or high_conversion_share
    return downgrade_confidence(base, 1) if should_downgrade else base


def score_demand_confidence(
    stats: MarketStats,
    *,
    was_broadened: bool = False,
    thresholds: ConfidenceThresholds = ConfidenceThresholds(),
) -> ConfidenceLevel:
    """Score confidence for demand/volume insights."""
    n = stats.total_relevant
    if n >= thresholds.demand_high:
        base: ConfidenceLevel = "High"
    elif n >= thresholds.demand_medium:
        base = "Medium"
    else:
        base = "Low"

    return _apply_downgrades(
        base,
        any_batch_failed=stats.batches_failed > 0,
        was_broadened=was_broadened,
        snippets_only=False,
    )


def score_compensation_confidence(
    stats: MarketStats,
    *,
    was_broadened: bool = False,
    thresholds: ConfidenceThresholds = ConfidenceThresholds(),
) -> ConfidenceLevel:
    """Score confidence for compensation insights."""
    n = stats.disclosed_salary_count
    dispersion_ok = (
        stats.salary_median is not None
        and stats.salary_median > 0
        and stats.salary_q3 is not None
        and (stats.salary_q3 / stats.salary_median) <= thresholds.comp_max_dispersion
    )

    if n >= thresholds.comp_high and dispersion_ok:
        base: ConfidenceLevel = "High"
    elif n >= thresholds.comp_medium:
        base = "Medium"
    else:
        base = "Low"

    return _apply_downgrades(
        base,
        any_batch_failed=stats.batches_failed > 0,
        was_broadened=was_broadened,
        snippets_only=False,
        high_conversion_share=stats.salary_converted_share > thresholds.converted_share_downgrade,
    )


def score_skill_confidence(
    skill_count: int,
    stats: MarketStats,
    *,
    was_broadened: bool = False,
    snippets_only: bool = True,
    thresholds: ConfidenceThresholds = ConfidenceThresholds(),
) -> ConfidenceLevel:
    """Score confidence for skill insights (downgraded when snippets-only)."""
    if skill_count >= thresholds.skill_high:
        base: ConfidenceLevel = "High"
    elif skill_count >= thresholds.skill_medium:
        base = "Medium"
    else:
        base = "Low"

    return _apply_downgrades(
        base,
        any_batch_failed=stats.batches_failed > 0,
        was_broadened=was_broadened,
        snippets_only=snippets_only,
    )
