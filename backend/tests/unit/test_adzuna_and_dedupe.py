"""Unit and failure-injection tests for Adzuna client, @tool, dedupe, and replay."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.messages import ToolMessage

from talent_scout.analysis.dedupe import dedupe_postings
from talent_scout.tools.adzuna import (
    AdzunaAuthError,
    AdzunaClient,
    make_search_jobs_tool,
    normalize_adzuna_posting,
)
from talent_scout.tools.limiter import CircuitBreaker
from talent_scout.tools.replay import ReplayStore


def _raw_posting(
    pid: str = "1", *, predicted: str = "0", title: str = "Data Analyst"
) -> dict[str, Any]:
    return {
        "id": pid,
        "title": title,
        "company": {"display_name": "Acme Ltd"},
        "location": {"display_name": "London"},
        "description": "SQL Python Tableau " * 40,
        "salary_min": 50000,
        "salary_max": 60000,
        "salary_is_predicted": predicted,
        "created": "2026-12-01T10:00:00Z",
        "redirect_url": f"https://www.adzuna.co.uk/jobs/details/{pid}",
    }


def test_normalize_infers_currency_predicted_and_truncates_snippet() -> None:
    p_gb = normalize_adzuna_posting(_raw_posting("1", predicted="0"), country="gb")
    p_in = normalize_adzuna_posting(_raw_posting("2", predicted="1"), country="in")
    p_us = normalize_adzuna_posting(_raw_posting("3", predicted="0"), country="us")

    assert p_gb.currency == "GBP"
    assert p_gb.salary_is_predicted is False
    assert len(p_gb.description_snippet) <= 500
    assert p_in.currency == "INR"
    assert p_in.salary_is_predicted is True
    assert p_us.currency == "USD"


def test_dedupe_catches_reposted_job_with_different_id() -> None:
    p1 = normalize_adzuna_posting(_raw_posting("100"), country="gb")
    p2_repost = normalize_adzuna_posting(_raw_posting("200"), country="gb")
    unique, removed = dedupe_postings([p1, p2_repost])
    assert [p.id for p in unique] == ["100"]
    assert removed == 1


def test_search_jobs_tool_returns_compact_summary_and_artifact() -> None:
    client = AdzunaClient(mode="replay")
    search_jobs = make_search_jobs_tool(client)
    msg = search_jobs.invoke(
        {
            "name": "search_jobs",
            "args": {"what": "data analyst", "where": "london", "country": "gb", "page": 1},
            "id": "call-1",
            "type": "tool_call",
        }
    )
    assert isinstance(msg, ToolMessage)
    assert "returned=10" in str(msg.content)
    assert isinstance(msg.artifact, dict)
    assert len(msg.artifact["postings"]) == 10


def test_live_429_retries_respecting_retry_after_and_succeeds() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"count": 1, "results": [_raw_posting("99")]})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = AdzunaClient(
        app_id="id",
        app_key="key",
        mode="live",
        http_client=http,
        sleep_fn=lambda _: None,
    )
    postings, count, event = client.search(what="data analyst", where="london", country="gb")
    assert attempts == 2
    assert count == 1
    assert len(postings) == 1
    assert event.error is None


def test_live_401_fails_fast_without_retries() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(401, json={"error": "unauthorized"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = AdzunaClient(
        app_id="bad",
        app_key="bad",
        mode="live",
        http_client=http,
        sleep_fn=lambda _: None,
    )
    with pytest.raises(AdzunaAuthError):
        client.search(what="data analyst", where="london", country="gb")
    assert attempts == 1


@pytest.mark.parametrize(
    "scenario",
    ["timeout", "5xx", "malformed_json", "zero_results"],
)
def test_live_failure_modes_degrade_without_crashing(scenario: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if scenario == "timeout":
            raise httpx.ReadTimeout("timed out")
        if scenario == "5xx":
            return httpx.Response(503)
        if scenario == "malformed_json":
            return httpx.Response(200, content=b"{not-valid-json")
        return httpx.Response(200, json={"count": 0, "results": []})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = AdzunaClient(
        app_id="id",
        app_key="key",
        mode="live",
        http_client=http,
        circuit_breaker=CircuitBreaker(failure_threshold=5),
        sleep_fn=lambda _: None,
    )
    postings, count, event = client.search(what="data analyst", where="london", country="gb")
    assert postings == []
    assert count == 0
    if scenario == "zero_results":
        assert event.error is None
    else:
        assert event.error is not None


def test_replay_store_record_redacts_adref(tmp_path: Path) -> None:
    store = ReplayStore(fixtures_dir=tmp_path)
    out = store.record(
        "sample",
        {"count": 1, "results": [{"id": "1", "adref": "eyJhbGciOiJIUzI1NiJ9.secret.sig"}]},
    )
    text = out.read_text(encoding="utf-8")
    assert "eyJhbGciOiJIUzI1NiJ9" not in text
    assert "fixture-adref-1" in text
