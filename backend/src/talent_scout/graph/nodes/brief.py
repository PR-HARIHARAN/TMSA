"""Structured brief generation, deterministic validation, and finalization nodes."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from talent_scout.analysis.confidence import (
    score_compensation_confidence,
    score_demand_confidence,
    score_skill_confidence,
)
from talent_scout.analysis.outlook import compute_hiring_outlook
from talent_scout.llm.factory import invoke_structured_with_fallback
from talent_scout.llm.prompts.brief import BriefDraft, build_brief_messages
from talent_scout.models.analysis import MarketStats
from talent_scout.models.brief import (
    EvidenceItem,
    Insight,
    MarketBrief,
    Recommendation,
)
from talent_scout.models.posting import Posting
from talent_scout.state import AgentState


def _build_run_notes(state: AgentState, stats: MarketStats) -> list[str]:
    notes: list[str] = []
    questions = state.get("questions", [])
    answers = state.get("answers", [])
    if questions:
        notes.append(f"Clarification rounds: {state.get('clarify_rounds', 0)}")
        for q, a in zip(questions, answers, strict=False):
            notes.append(f"Q: {q} | A: {a}")

    for assumption in state.get("assumptions", []):
        notes.append(f"Assumption: {assumption}")

    notes.append(
        f"Postings: fetched={stats.total_fetched}, relevant={stats.total_relevant}, "
        f"disclosed_salaries={stats.disclosed_salary_count} ({stats.disclosure_share:.0%})"
    )
    if stats.batches_total > 0:
        notes.append(
            f"Batches: {stats.batches_succeeded} of {stats.batches_total} succeeded"
            + (f" ({stats.batches_failed} failed)" if stats.batches_failed else "")
        )
    if stats.outliers_trimmed > 0:
        notes.append(f"Outlier salaries trimmed (IQR): {stats.outliers_trimmed}")
    for sa in stats.salary_assumptions[:5]:
        notes.append(f"Salary conversion: {sa}")
    if state.get("insufficient", False):
        notes.append("Thin-data caveat: insufficient relevant postings even after broadening.")
    for warning in state.get("warnings", []):
        notes.append(f"Warning: {warning}")
    notes.append("Source attribution: The Adzuna API (https://www.adzuna.com).")
    return notes


def _build_evidence_index(
    postings: list[Posting],
    evidence_ids: set[str],
) -> dict[str, EvidenceItem]:
    index: dict[str, EvidenceItem] = {}
    for p in postings:
        if p.id in evidence_ids:
            index[p.id] = EvidenceItem(
                id=p.id,
                title=p.title,
                company=p.company,
                location=p.location,
                url=p.redirect_url,
            )
    return index


def _format_salary_band(stats: MarketStats) -> str:
    if stats.salary_median is None:
        return "Undisclosed (0% salary disclosure)"
    curr = stats.currency or "USD"
    if stats.salary_q1 is not None and stats.salary_q3 is not None:
        return (
            f"{curr} {stats.salary_q1:,.0f} - {stats.salary_q3:,.0f} "
            f"(median {stats.salary_median:,.0f})"
        )
    return f"{curr} {stats.salary_median:,.0f} (median)"


def _deterministic_draft(
    state: AgentState,
    stats: MarketStats,
    default_outlook_reason: str,
) -> BriefDraft:
    req = state["request"]
    insufficient = state.get("insufficient", False)
    band = _format_salary_band(stats)
    top_skill_names = [s for s, _ in stats.top_skills[:5]]

    caveat = " Note: sample size is thin after broadening." if insufficient else ""
    summary = (
        f"Analysed {stats.total_fetched} postings for {req.role} in {req.location}, "
        f"identifying {stats.total_relevant} relevant openings.{caveat} "
        f"Advertised compensation has a {stats.disclosure_share:.0%} disclosure rate "
        f"with band {band}."
    )
    demand_claim = (
        f"Found {stats.total_relevant} relevant postings out of {stats.total_fetched} fetched "
        f"across {len(stats.top_employers)} top employers."
    )
    comp_claim = f"Disclosed pay across {stats.disclosed_salary_count} postings indicates {band}."
    skill_claim = (
        f"Top requested skills include {', '.join(top_skill_names)}."
        if top_skill_names
        else "No dominant skill keywords were extracted from the available snippets."
    )
    return BriefDraft(
        summary=summary,
        demand_claim=demand_claim,
        compensation_claim=comp_claim,
        skill_claim=skill_claim,
        recommendations=[
            Recommendation(
                target_title=req.role,
                salary_band=band,
                top_skills=top_skill_names,
            )
        ],
        outlook_reason=default_outlook_reason,
    )


def make_write_brief_node(
    *,
    primary_model: BaseChatModel | None = None,
    fallback_model: BaseChatModel | None = None,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build write_brief node using structured output with fallback."""

    def write_brief(state: AgentState) -> dict[str, Any]:
        stats = state.get("stats") or MarketStats()
        postings = state.get("postings", [])
        was_broadened = state.get("retries_used", 0) > 0
        insufficient = state.get("insufficient", False)
        outlook_res = compute_hiring_outlook(stats)

        draft: BriefDraft | None = None
        if primary_model is not None:
            messages = build_brief_messages(
                request=state["request"],
                stats=stats,
                outlook=outlook_res,
                insufficient=insufficient,
                validation_errors=state.get("validation_errors"),
            )
            try:
                draft = invoke_structured_with_fallback(
                    (primary_model, fallback_model),
                    BriefDraft,
                    messages,
                )
            except Exception:
                draft = None

        if draft is None:
            draft = _deterministic_draft(state, stats, outlook_res.default_reason)

        recommendations = draft.recommendations or [
            Recommendation(
                target_title=state["request"].role,
                salary_band=_format_salary_band(stats),
                top_skills=[s for s, _ in stats.top_skills[:5]],
            )
        ]

        demand_ev = stats.relevant_ids[:20]
        comp_ev = stats.salary_evidence_ids[:20]
        insights: list[Insight] = [
            Insight(
                topic="Demand & Volume",
                claim=draft.demand_claim,
                confidence=score_demand_confidence(stats, was_broadened=was_broadened),
                n_postings=stats.total_relevant,
                evidence_ids=demand_ev,
            ),
            Insight(
                topic="Compensation",
                claim=draft.compensation_claim,
                confidence=score_compensation_confidence(stats, was_broadened=was_broadened),
                n_postings=stats.disclosed_salary_count,
                evidence_ids=comp_ev,
            ),
        ]

        if stats.top_skills:
            top_skill, top_count = stats.top_skills[0]
            skill_ev = stats.skill_evidence_ids.get(top_skill, [])[:20]
            insights.append(
                Insight(
                    topic=f"Top Skill ({top_skill})",
                    claim=draft.skill_claim,
                    confidence=score_skill_confidence(
                        top_count, stats, was_broadened=was_broadened, snippets_only=True
                    ),
                    n_postings=top_count,
                    evidence_ids=skill_ev,
                )
            )

        all_ev_ids = {eid for ins in insights for eid in ins.evidence_ids}
        evidence_index = _build_evidence_index(postings, all_ev_ids)
        run_notes = _build_run_notes(state, stats)

        brief = MarketBrief(
            summary=_clamp_summary_sentences(draft.summary, insufficient=insufficient),
            insights=insights,
            recommendations=recommendations,
            outlook=outlook_res.outlook,
            outlook_reason=draft.outlook_reason.replace("\n", " ").strip(),
            run_notes=run_notes,
            evidence_index=evidence_index,
        )
        return {
            "brief": brief,
            "brief_attempts": state.get("brief_attempts", 0) + 1,
        }

    return write_brief


_ABBREV_DOT_RE = re.compile(r"\b(U\.S|U\.K|e\.g|i\.e|vs|etc|Dr|Mr|Ms|Sr|Jr)\.", re.IGNORECASE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<!\d)[.!?]+(?=\s+|$)")


def _split_sentences(text: str) -> list[str]:
    """Split prose into sentences without breaking on decimals or common abbreviations."""
    masked = _ABBREV_DOT_RE.sub(lambda m: m.group(0).replace(".", "\x00"), text.strip())
    parts = [p.replace("\x00", ".").strip() for p in _SENTENCE_SPLIT_RE.split(masked) if p.strip()]
    return parts


def _clamp_summary_sentences(summary: str, *, insufficient: bool) -> str:
    """Keep LLM summaries within 2-4 sentences so verbose outputs don't fail validation."""
    sentences = _split_sentences(summary)
    if len(sentences) <= 4:
        return summary.strip()
    kept = sentences[:3]
    if insufficient and not any("thin" in s.lower() or "insufficient" in s.lower() for s in kept):
        thin_sentence = next(
            (s for s in sentences[3:] if "thin" in s.lower() or "insufficient" in s.lower()),
            "Sample size is thin after broadening",
        )
        kept = [*sentences[:2], thin_sentence]
    return ". ".join(s.rstrip(".!?") for s in kept) + "."


def validate_brief(state: AgentState) -> dict[str, Any]:
    """Validate schema, sentence bounds, number-to-stats consistency, outlook, and run notes."""
    brief = state.get("brief")
    stats = state.get("stats") or MarketStats()
    errors: list[str] = []

    if brief is None:
        return {"validation_errors": ["MarketBrief is missing."]}

    sentences = _split_sentences(brief.summary)
    if not (2 <= len(sentences) <= 4):
        errors.append(f"Summary must be 2-3 sentences (found {len(sentences)}).")

    expected_outlook = compute_hiring_outlook(stats).outlook
    if brief.outlook != expected_outlook:
        errors.append(
            f"Outlook {brief.outlook!r} does not match deterministic {expected_outlook!r}."
        )

    if not brief.outlook_reason.strip() or "\n" in brief.outlook_reason:
        errors.append("outlook_reason must be a non-empty single line.")

    if not brief.run_notes:
        errors.append("run_notes must not be empty.")

    if "adzuna" not in brief.attribution.lower():
        errors.append("Adzuna attribution is missing.")

    if state.get("insufficient", False):
        combined = f"{brief.summary} {' '.join(brief.run_notes)}".lower()
        if "thin" not in combined and "insufficient" not in combined:
            errors.append("Thin-data run must explicitly state insufficient/thin data.")

    for ins in brief.insights:
        if ins.n_postings > 0 and not ins.evidence_ids:
            errors.append(
                f"Insight {ins.topic!r} has n_postings={ins.n_postings} but no evidence_ids."
            )
        if ins.topic == "Demand & Volume" and ins.n_postings != stats.total_relevant:
            errors.append(
                f"Demand insight n_postings ({ins.n_postings}) != "
                f"stats.total_relevant ({stats.total_relevant})."
            )
        elif ins.topic == "Compensation" and ins.n_postings != stats.disclosed_salary_count:
            errors.append(
                f"Compensation insight n_postings ({ins.n_postings}) != "
                f"stats.disclosed_salary_count ({stats.disclosed_salary_count})."
            )
        elif ins.topic.startswith("Top Skill (") and stats.top_skills:
            expected_skill_count = stats.top_skills[0][1]
            if ins.n_postings != expected_skill_count:
                errors.append(
                    f"Skill insight n_postings ({ins.n_postings}) != "
                    f"top skill count ({expected_skill_count})."
                )

    return {"validation_errors": errors}


def finalize(state: AgentState) -> dict[str, Any]:
    """Finalize the brief, appending a warning if brief validation never converged."""
    brief = state.get("brief")
    errors = state.get("validation_errors", [])
    if brief is not None and errors:
        return {"warnings": [f"Brief finalized after validation warnings: {'; '.join(errors)}"]}
    return {}
