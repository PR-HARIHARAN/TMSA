"""Replay fixture loader and sanitized recorder for offline Adzuna testing."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def normalize_query_key(
    *,
    country: str,
    what: str,
    where: str,
    page: int,
    max_days_old: int,
    results_per_page: int = 50,
) -> str:
    """Build a deterministic cache/fixture key from search parameters."""
    return (
        f"{_clean(country)}|{_clean(what)}|{_clean(where)}|"
        f"p={page}|d={max_days_old}|n={results_per_page}"
    )


def sanitize_adzuna_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Redact JWT-shaped adref tokens before writing recorded fixtures."""
    cloned = json.loads(json.dumps(payload))
    for idx, item in enumerate(cloned.get("results", []), start=1):
        if isinstance(item, dict) and "adref" in item:
            item["adref"] = f"fixture-adref-{idx}"
    return cloned  # type: ignore[no-any-return]


class ReplayStore:
    """Serves Adzuna JSON payloads from registered fixtures or a fixture directory."""

    def __init__(self, fixtures_dir: Path = Path("tests/fixtures/adzuna")) -> None:
        self.fixtures_dir = fixtures_dir
        self._memory_fixtures: dict[str, dict[str, Any]] = {}

    def register(self, key: str, payload: dict[str, Any]) -> None:
        """Register an in-memory fixture payload for an exact normalized query key."""
        self._memory_fixtures[key] = payload

    def get(
        self,
        *,
        country: str,
        what: str,
        where: str,
        page: int,
        max_days_old: int,
        results_per_page: int = 50,
    ) -> dict[str, Any]:
        """Look up a matching fixture, falling back to gb_sample.json or empty results."""
        key = normalize_query_key(
            country=country,
            what=what,
            where=where,
            page=page,
            max_days_old=max_days_old,
            results_per_page=results_per_page,
        )
        if key in self._memory_fixtures:
            return self._memory_fixtures[key]

        # Match slug file if present: e.g. gb_data_analyst_london_p1.json
        slug = re.sub(r"[^a-z0-9]+", "_", f"{country}_{what}_{where}_p{page}".lower()).strip("_")
        candidate = self.fixtures_dir / f"{slug}.json"
        if candidate.exists():
            return json.loads(candidate.read_text(encoding="utf-8"))  # type: ignore[no-any-return]

        # Fallback to captured UK sample on page 1 when country=gb and query mentions analyst/london
        gb_sample = self.fixtures_dir / "gb_sample.json"
        if page == 1 and country.lower() == "gb" and gb_sample.exists():
            return json.loads(gb_sample.read_text(encoding="utf-8"))  # type: ignore[no-any-return]

        return {"count": 0, "results": []}

    def record(self, slug: str, payload: dict[str, Any]) -> Path:
        """Persist a sanitized Adzuna response payload to the fixtures directory."""
        self.fixtures_dir.mkdir(parents=True, exist_ok=True)
        out_path = self.fixtures_dir / f"{slug}.json"
        sanitized = sanitize_adzuna_payload(payload)
        out_path.write_text(json.dumps(sanitized, indent=2) + "\n", encoding="utf-8")
        return out_path
