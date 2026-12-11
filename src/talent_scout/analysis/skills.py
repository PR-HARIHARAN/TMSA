"""Skill alias normalization, fuzzy merging, and once-per-posting counting."""

from __future__ import annotations

import re
from collections import defaultdict

from rapidfuzz import fuzz

SKILL_ALIASES: dict[str, str] = {
    "py": "Python",
    "python3": "Python",
    "python 3": "Python",
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "mssql": "SQL Server",
    "ms sql": "SQL Server",
    "sql server": "SQL Server",
    "powerbi": "Power BI",
    "power bi": "Power BI",
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "GCP",
    "google cloud": "GCP",
    "google cloud platform": "GCP",
    "azure": "Azure",
    "microsoft azure": "Azure",
    "react.js": "React",
    "reactjs": "React",
    "node.js": "Node.js",
    "nodejs": "Node.js",
    "ci/cd": "CI/CD",
    "cicd": "CI/CD",
    "ml": "Machine Learning",
    "machine learning": "Machine Learning",
    "ai": "AI",
    "genai": "Generative AI",
    "llm": "LLMs",
    "llms": "LLMs",
}

_FALLBACK_KEYWORDS: tuple[str, ...] = (
    "Python",
    "SQL",
    "Excel",
    "Power BI",
    "Tableau",
    "R",
    "AWS",
    "Azure",
    "GCP",
    "Spark",
    "Snowflake",
    "dbt",
    "Looker",
    "Kubernetes",
    "Docker",
    "React",
    "TypeScript",
    "JavaScript",
    "Java",
    "Go",
    "PostgreSQL",
    "Git",
)


def canonicalize_skill(raw: str, known_canonical: list[str] | None = None) -> str:
    """Normalize a skill string using exact aliases and optional fuzzy match."""
    cleaned = " ".join(raw.strip().split())
    if not cleaned:
        return ""
    lower = cleaned.lower()
    if lower in SKILL_ALIASES:
        return SKILL_ALIASES[lower]

    if known_canonical:
        for candidate in known_canonical:
            if fuzz.ratio(lower, candidate.lower()) >= 90:
                return candidate

    # Preserve common uppercase acronyms (SQL, ETL, BI, R)
    if cleaned.isupper() and len(cleaned) <= 6:
        return cleaned
    return cleaned.title() if cleaned.islower() else cleaned


def extract_skills_deterministic(text: str) -> list[str]:
    """Fallback keyword skill extraction from snippet text when LLM batch fails."""
    found: list[str] = []
    for skill in _FALLBACK_KEYWORDS:
        pattern = rf"(?<![a-z0-9]){re.escape(skill.lower())}(?![a-z0-9])"
        if re.search(pattern, text.lower()):
            found.append(skill)
    return found


def aggregate_skills(
    posting_skills: list[tuple[str, list[str]]],
) -> tuple[list[tuple[str, int]], dict[str, list[str]]]:
    """Count each canonical skill at most once per posting.

    Returns (sorted [(skill, count)], {skill: [posting_ids]}).
    """
    counts: dict[str, int] = defaultdict(int)
    evidence: dict[str, list[str]] = defaultdict(list)
    seen_canonical: list[str] = []

    for posting_id, raw_skills in posting_skills:
        per_posting_unique: set[str] = set()
        for raw in raw_skills:
            canon = canonicalize_skill(raw, seen_canonical)
            if not canon:
                continue
            if canon not in seen_canonical:
                seen_canonical.append(canon)
            per_posting_unique.add(canon)

        for skill in per_posting_unique:
            counts[skill] += 1
            evidence[skill].append(posting_id)

    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return ranked, dict(evidence)
