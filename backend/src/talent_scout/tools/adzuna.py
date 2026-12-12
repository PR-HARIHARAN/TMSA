"""Adzuna API client, normalizer, and LangChain @tool wrapper."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any, Literal

import httpx
from langchain_core.tools import BaseTool, tool
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from talent_scout.analysis.dedupe import compute_posting_fingerprint
from talent_scout.models.posting import FetchEvent, Posting
from talent_scout.tools.cache import TTLCache
from talent_scout.tools.limiter import (
    BudgetExceededError,
    CallBudget,
    CircuitBreaker,
    CircuitOpenError,
    TokenBucketLimiter,
)
from talent_scout.tools.replay import ReplayStore, normalize_query_key

COUNTRY_CURRENCY: dict[str, str] = {
    "gb": "GBP",
    "us": "USD",
    "in": "INR",
    "ca": "CAD",
    "au": "AUD",
    "de": "EUR",
    "fr": "EUR",
    "nl": "EUR",
    "sg": "SGD",
}


class AdzunaAuthError(RuntimeError):
    """Non-retryable authentication/authorization error (401/403)."""


class AdzunaTransientError(RuntimeError):
    """Retryable upstream error (429, 5xx, timeout, or invalid JSON)."""

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def _parse_predicted_flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return False


def normalize_adzuna_posting(raw: dict[str, Any], *, country: str) -> Posting:
    """Normalize a single Adzuna result object into a bounded Posting model."""
    company_obj = raw.get("company")
    company = (
        str(company_obj.get("display_name", ""))
        if isinstance(company_obj, dict)
        else str(company_obj or "")
    )

    location_obj = raw.get("location")
    location = (
        str(location_obj.get("display_name", ""))
        if isinstance(location_obj, dict)
        else str(location_obj or "")
    )

    title = str(raw.get("title") or "").strip()
    snippet = str(raw.get("description") or "").strip()[:500]
    country_norm = country.strip().lower()
    currency = COUNTRY_CURRENCY.get(country_norm, "")

    sal_min_raw = raw.get("salary_min")
    sal_max_raw = raw.get("salary_max")
    sal_min = float(sal_min_raw) if sal_min_raw is not None else None
    sal_max = float(sal_max_raw) if sal_max_raw is not None else None

    fingerprint = compute_posting_fingerprint(
        title=title,
        company=company,
        location=location,
        description_snippet=snippet,
    )

    return Posting(
        id=str(raw.get("id") or fingerprint),
        title=title,
        company=company,
        location=location,
        country=country_norm,
        currency=currency,
        salary_min=sal_min,
        salary_max=sal_max,
        salary_is_predicted=_parse_predicted_flag(raw.get("salary_is_predicted")),
        description_snippet=snippet,
        created=str(raw.get("created") or ""),
        redirect_url=str(raw.get("redirect_url") or ""),
        contract_time=raw.get("contract_time"),
        contract_type=raw.get("contract_type"),
        fingerprint=fingerprint,
    )


def _wait_respecting_retry_after(retry_state: RetryCallState) -> float:
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    if isinstance(exc, AdzunaTransientError) and exc.retry_after is not None:
        return min(exc.retry_after, 15.0)
    wait_fn = wait_exponential_jitter(multiplier=0.5, max=8.0)
    return float(wait_fn(retry_state))


class AdzunaClient:
    """Reliable Adzuna /search client supporting live and replay modes."""

    BASE_URL = "https://api.adzuna.com/v1/api/jobs"

    def __init__(
        self,
        *,
        app_id: str = "",
        app_key: str = "",
        mode: Literal["live", "replay"] = "replay",
        http_client: httpx.Client | None = None,
        replay_store: ReplayStore | None = None,
        cache: TTLCache[dict[str, Any]] | None = None,
        limiter: TokenBucketLimiter | None = None,
        budget: CallBudget | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        timeout_seconds: float = 15.0,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.app_id = app_id
        self.app_key = app_key
        self.mode = mode
        self._http = http_client or httpx.Client(timeout=timeout_seconds)
        self._owns_http = http_client is None
        self.replay_store = replay_store or ReplayStore()
        self.cache = cache or TTLCache()
        self.limiter = limiter or TokenBucketLimiter(rate_per_second=2.0, capacity=5)
        self.budget = budget or CallBudget(max_calls=10)
        self.circuit_breaker = circuit_breaker or CircuitBreaker()
        self.sleep_fn = sleep_fn

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def search(
        self,
        *,
        what: str,
        where: str = "",
        country: str = "gb",
        page: int = 1,
        max_days_old: int = 30,
        results_per_page: int = 50,
    ) -> tuple[list[Posting], int, FetchEvent]:
        """Search Adzuna postings and return (postings, total_count, FetchEvent)."""
        key = normalize_query_key(
            country=country,
            what=what,
            where=where,
            page=page,
            max_days_old=max_days_old,
            results_per_page=results_per_page,
        )

        cached = self.cache.get(key)
        if cached is not None:
            postings = [
                normalize_adzuna_posting(item, country=country)
                for item in cached.get("results", [])
                if isinstance(item, dict)
            ]
            event = FetchEvent(
                query=what,
                country=country,
                page=page,
                status=200,
                returned_count=len(postings),
                cache_hit=True,
            )
            return postings, int(cached.get("count", len(postings))), event

        if self.mode == "replay":
            payload = self.replay_store.get(
                country=country,
                what=what,
                where=where,
                page=page,
                max_days_old=max_days_old,
                results_per_page=results_per_page,
            )
            self.cache.set(key, payload)
            postings = [
                normalize_adzuna_posting(item, country=country)
                for item in payload.get("results", [])
                if isinstance(item, dict)
            ]
            event = FetchEvent(
                query=what,
                country=country,
                page=page,
                status=200,
                returned_count=len(postings),
                cache_hit=False,
            )
            return postings, int(payload.get("count", len(postings))), event

        # Live mode
        try:
            self.circuit_breaker.check()
            self.budget.consume()
            self.limiter.acquire()
            payload = self._fetch_live_with_retries(
                country=country,
                page=page,
                what=what,
                where=where,
                max_days_old=max_days_old,
                results_per_page=results_per_page,
            )
            self.circuit_breaker.record_success()
        except AdzunaAuthError:
            raise
        except (BudgetExceededError, CircuitOpenError, AdzunaTransientError) as exc:
            if isinstance(exc, AdzunaTransientError):
                self.circuit_breaker.record_failure()
            event = FetchEvent(
                query=what,
                country=country,
                page=page,
                status=None,
                returned_count=0,
                cache_hit=False,
                error=str(exc),
            )
            return [], 0, event

        self.cache.set(key, payload)
        postings = [
            normalize_adzuna_posting(item, country=country)
            for item in payload.get("results", [])
            if isinstance(item, dict)
        ]
        event = FetchEvent(
            query=what,
            country=country,
            page=page,
            status=200,
            returned_count=len(postings),
            cache_hit=False,
        )
        return postings, int(payload.get("count", len(postings))), event

    def _fetch_live_with_retries(
        self,
        *,
        country: str,
        page: int,
        what: str,
        where: str,
        max_days_old: int,
        results_per_page: int,
    ) -> dict[str, Any]:
        @retry(
            retry=retry_if_exception_type(AdzunaTransientError),
            stop=stop_after_attempt(3),
            wait=_wait_respecting_retry_after,
            sleep=self.sleep_fn,
            reraise=True,
        )
        def _call() -> dict[str, Any]:
            url = f"{self.BASE_URL}/{country.lower()}/search/{page}"
            params: dict[str, str | int] = {
                "app_id": self.app_id,
                "app_key": self.app_key,
                "what": what,
                "results_per_page": min(max(results_per_page, 1), 50),
                "max_days_old": max_days_old,
            }
            if where.strip():
                params["where"] = where.strip()

            try:
                resp = self._http.get(url, params=params)
            except httpx.TimeoutException as exc:
                raise AdzunaTransientError(f"Adzuna request timed out: {exc}") from exc
            except httpx.HTTPError as exc:
                raise AdzunaTransientError(f"Adzuna HTTP error: {exc}") from exc

            if resp.status_code in (401, 403):
                raise AdzunaAuthError(f"Adzuna authentication failed with HTTP {resp.status_code}")
            if resp.status_code == 429:
                ra_raw = resp.headers.get("Retry-After")
                retry_after = float(ra_raw) if ra_raw and ra_raw.isdigit() else None
                raise AdzunaTransientError(
                    "Adzuna rate limit exceeded (HTTP 429)", retry_after=retry_after
                )
            if resp.status_code >= 500:
                raise AdzunaTransientError(f"Adzuna server error HTTP {resp.status_code}")
            if resp.status_code >= 400:
                raise AdzunaTransientError(f"Adzuna client error HTTP {resp.status_code}")

            try:
                data = resp.json()
            except json.JSONDecodeError as exc:
                raise AdzunaTransientError(f"Malformed JSON from Adzuna: {exc}") from exc
            if not isinstance(data, dict):
                raise AdzunaTransientError("Unexpected non-object JSON from Adzuna")
            return data

        return _call()


def make_search_jobs_tool(client: AdzunaClient) -> BaseTool:
    """Create a LangChain @tool bound to the given AdzunaClient instance."""

    @tool(response_format="content_and_artifact")
    def search_jobs(
        what: str,
        where: str = "",
        country: str = "gb",
        page: int = 1,
        max_days_old: int = 30,
        results_per_page: int = 50,
    ) -> tuple[str, dict[str, Any]]:
        """Search Adzuna job postings for a role query and location.

        Returns a compact summary for the model and full normalized postings as an artifact.
        """
        postings, total_count, event = client.search(
            what=what,
            where=where,
            country=country,
            page=page,
            max_days_old=max_days_old,
            results_per_page=results_per_page,
        )
        sample_titles = [p.title for p in postings[:5]]
        summary = (
            f"query={what!r} where={where!r} country={country} page={page}: "
            f"returned={len(postings)} total_count={total_count} "
            f"cache_hit={event.cache_hit} error={event.error or 'none'} "
            f"samples={sample_titles}"
        )
        artifact = {
            "postings": postings,
            "total_count": total_count,
            "event": event,
        }
        return summary, artifact

    return search_jobs
