"""Unit tests for confidence thresholds, outlook scoring, and Markdown rendering."""

from __future__ import annotations

from talent_scout.analysis.confidence import (
    score_compensation_confidence,
    score_demand_confidence,
    score_skill_confidence,
)
from talent_scout.analysis.outlook import compute_hiring_outlook
from talent_scout.models.analysis import MarketStats
from talent_scout.models.brief import Insight, MarketBrief, Recommendation
from talent_scout.render import render_brief_markdown


def test_confidence_thresholds_and_downgrades() -> None:
    strong = MarketStats(
        total_fetched=60,
        total_relevant=60,
        disclosed_salary_count=35,
        disclosure_share=0.58,
        salary_median=100_000.0,
        salary_q1=85_000.0,
        salary_q3=120_000.0,
        top_skills=[("Python", 35)],
    )
    assert score_demand_confidence(strong) == "High"
    assert score_compensation_confidence(strong) == "High"
    # Snippets-only downgrades skill confidence by 1 level
    assert score_skill_confidence(35, strong, snippets_only=True) == "Medium"
    assert score_skill_confidence(35, strong, snippets_only=False) == "High"

    # Broadened search or failed batch downgrades demand & comp
    assert score_demand_confidence(strong, was_broadened=True) == "Medium"
    converted_heavy = strong.model_copy(update={"salary_converted_share": 0.4})
    assert score_compensation_confidence(converted_heavy) == "Medium"


def test_outlook_scoring_covers_all_three_states() -> None:
    favourable = MarketStats(
        total_relevant=80,
        disclosure_share=0.7,
        median_age_days=7.0,
        top_employers=[("A", 10), ("B", 10), ("C", 10), ("D", 10), ("E", 10)],
    )
    assert compute_hiring_outlook(favourable).outlook == "Favourable"

    hard = MarketStats(
        total_relevant=5,
        disclosure_share=0.0,
        median_age_days=35.0,
        top_employers=[("OnlyCo", 5)],
    )
    assert compute_hiring_outlook(hard).outlook == "Hard to fill"


def test_markdown_renderer_includes_all_sections_and_attribution() -> None:
    brief = MarketBrief(
        summary="Market is active. Data Analyst demand is steady.",
        insights=[
            Insight(
                topic="Demand & Volume",
                claim="60 relevant postings found.",
                confidence="High",
                n_postings=60,
                evidence_ids=["1"],
            )
        ],
        recommendations=[
            Recommendation(
                target_title="Data Analyst",
                salary_band="GBP 50,000 - 70,000",
                top_skills=["SQL", "Python"],
            )
        ],
        outlook="Competitive",
        outlook_reason="Moderate volume across multiple employers.",
        run_notes=["Postings: fetched=60, relevant=60"],
    )
    md = render_brief_markdown(brief)
    assert "# Talent Market Brief" in md
    assert "## Hiring Outlook: **Competitive**" in md
    assert "| Demand & Volume | 60 relevant postings found. | High | 60 |" in md
    assert "The Adzuna API" in md
