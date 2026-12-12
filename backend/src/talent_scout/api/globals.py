"""Process-wide shared limiters, secret redaction, text sanitization, and tool registry."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from talent_scout.tools.limiter import CircuitBreaker, TokenBucketLimiter

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "app_id",
        "app_key",
        "api_key",
        "apikey",
        "authorization",
        "token",
        "secret",
        "password",
        "groq_api_key",
        "supabase_key",
        "database_url",
        "x-groq-api-key",
        "x-adzuna-app-id",
        "x-adzuna-app-key",
    }
)
_QUERY_SECRET_RE = re.compile(r"(?i)(app_id|app_key|api_key|token|secret|password)=([^&\s]+)")
_GROQ_KEY_RE = re.compile(r"gsk_[A-Za-z0-9_-]{8,}")


def sanitize_untrusted_text(text: str, *, max_len: int = 500) -> str:
    """Strip control characters and truncate untrusted job-description text for plain-text UI."""
    cleaned = _CONTROL_CHAR_RE.sub("", text).strip()
    return cleaned[:max_len]


def redact_url(url: str) -> str:
    """Remove credential query parameters from a URL before persisting or emitting."""
    if not url:
        return ""
    try:
        parts = urlsplit(url)
        if not parts.query:
            return url
        filtered = [
            (k, "[REDACTED]" if k.lower() in _SENSITIVE_KEYS else v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
        ]
        return urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urlencode(filtered), parts.fragment)
        )
    except ValueError:
        return _QUERY_SECRET_RE.sub(r"\1=[REDACTED]", url)


def redact_secrets(value: Any) -> Any:
    """Recursively redact sensitive keys and query-string credentials from payloads."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if str(k).lower() in _SENSITIVE_KEYS:
                out[str(k)] = "[REDACTED]"
            else:
                out[str(k)] = redact_secrets(v)
        return out
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    if isinstance(value, str):
        masked = _GROQ_KEY_RE.sub("gsk_[REDACTED]", value)
        if "http://" in masked or "https://" in masked:
            return redact_url(_QUERY_SECRET_RE.sub(r"\1=[REDACTED]", masked))
        return _QUERY_SECRET_RE.sub(r"\1=[REDACTED]", masked)
    return value


@dataclass
class SharedResources:
    """Process-wide shared Adzuna limiter/circuit-breaker and LLM concurrency gates."""

    adzuna_limiter: TokenBucketLimiter = field(
        default_factory=lambda: TokenBucketLimiter(rate_per_second=2.0, capacity=5)
    )
    adzuna_breaker: CircuitBreaker = field(
        default_factory=lambda: CircuitBreaker(failure_threshold=4, reset_timeout=30.0)
    )
    llm_semaphores: dict[str, asyncio.Semaphore] = field(
        default_factory=lambda: {
            "fast": asyncio.Semaphore(8),
            "primary": asyncio.Semaphore(4),
            "fallback": asyncio.Semaphore(4),
        }
    )


NODE_METADATA: list[dict[str, Any]] = [
    {"node": "general_chat", "label": "General assistant", "index": 0, "user_visible": True},
    {"node": "intake_request", "label": "Validating request", "index": 1, "user_visible": False},
    {
        "node": "assess_request",
        "label": "Checking request clarity",
        "index": 2,
        "user_visible": False,
    },
    {"node": "ask_user", "label": "Requesting clarification", "index": 2, "user_visible": True},
    {"node": "plan_search", "label": "Planning search", "index": 3, "user_visible": False},
    {"node": "approve_plan", "label": "Approving search plan", "index": 3, "user_visible": True},
    {"node": "fetch_postings", "label": "Fetching job postings", "index": 4, "user_visible": False},
    {"node": "broaden_search", "label": "Broadening search", "index": 4, "user_visible": False},
    {"node": "dispatch_batches", "label": "Dispatching batches", "index": 5, "user_visible": False},
    {"node": "analyse_batch", "label": "Analysing batches", "index": 5, "user_visible": False},
    {"node": "merge_analysis", "label": "Merging analysis", "index": 6, "user_visible": False},
    {
        "node": "compute_stats",
        "label": "Computing deterministic stats",
        "index": 6,
        "user_visible": False,
    },
    {"node": "write_brief", "label": "Synthesizing market brief", "index": 7, "user_visible": True},
    {"node": "validate_brief", "label": "Validating brief", "index": 7, "user_visible": False},
    {"node": "finalize", "label": "Finalizing deliverable", "index": 8, "user_visible": False},
]

TOOL_REGISTRY: list[dict[str, Any]] = [
    {
        "name": "search_jobs",
        "label": "Adzuna Job Search",
        "icon": "search",
        "description": "Searches Adzuna job postings by role query, location, country, and page.",
        "arg_schema": {
            "what": {"type": "string", "label": "Role query"},
            "where": {"type": "string", "label": "Location"},
            "country": {"type": "string", "label": "Country code"},
            "page": {"type": "integer", "label": "Page"},
            "max_days_old": {"type": "integer", "label": "Max age (days)"},
        },
    },
    {
        "name": "start_market_scout",
        "label": "Start Market Scout Pipeline",
        "icon": "play",
        "description": (
            "Invoked by the general chat assistant when a hiring market brief is requested, "
            "launching the full LangGraph research workflow."
        ),
        "arg_schema": {
            "role": {"type": "string", "label": "Target role"},
            "location": {"type": "string", "label": "Target location"},
            "seniority": {"type": "string", "label": "Seniority"},
            "remote": {"type": "string", "label": "Work mode"},
            "currency": {"type": "string", "label": "Currency"},
        },
    },
]
