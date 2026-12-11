"""Markdown renderer for MarketBrief deliverables."""

from __future__ import annotations

from talent_scout.models.brief import MarketBrief


def render_brief_markdown(brief: MarketBrief) -> str:
    """Render a MarketBrief into a structured Markdown report."""
    lines: list[str] = [
        "# Talent Market Brief",
        "",
        "## Executive Summary",
        brief.summary,
        "",
        f"## Hiring Outlook: **{brief.outlook}**",
        brief.outlook_reason,
        "",
        "## Market Insights",
        "| Topic | Insight | Confidence | Postings |",
        "|---|---|---|---|",
    ]
    for ins in brief.insights:
        lines.append(f"| {ins.topic} | {ins.claim} | {ins.confidence} | {ins.n_postings} |")

    lines.extend(["", "## Recommendations"])
    for rec in brief.recommendations:
        skills_str = ", ".join(rec.top_skills) if rec.top_skills else "N/A"
        lines.append(f"- **{rec.target_title}** — Band: `{rec.salary_band}` | Skills: {skills_str}")

    lines.extend(["", "## Run Notes"])
    for note in brief.run_notes:
        lines.append(f"- {note}")

    lines.extend(["", "---", f"*{brief.attribution}*"])
    return "\n".join(lines) + "\n"
