"""Provider-agnostic LLM factory and Groq rate-limit / model-rotation resilience."""

from __future__ import annotations

import contextlib
import re
import time
from collections.abc import Callable, Sequence
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, SystemMessage
from langchain_groq import ChatGroq
from pydantic import BaseModel, SecretStr

from talent_scout.config import Settings
from talent_scout.logging import get_logger

ModelTier = Literal["fast", "primary", "fallback"]


def _safe_log(level: str, event: str, **fields: object) -> None:
    with contextlib.suppress(ValueError, OSError):
        logger = get_logger("talent_scout.llm.factory")
        getattr(logger, level)(event, **fields)


GROQ_ROTATION_MODELS: tuple[str, ...] = (
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
)

_RETRY_MIN_SEC_RE = re.compile(
    r"(?:try again in|retry after[:\s]+)\s*(?:(\d+)m)?\s*(\d+(?:\.\d+)?)\s*(ms|s)?",
    re.IGNORECASE,
)


_GROQ_KEY_RE = re.compile(r"gsk_[A-Za-z0-9_-]+")


def _redact_error_text(exc: Exception | None) -> str:
    if exc is None:
        return "rate limit exceeded"
    text = _GROQ_KEY_RE.sub("[REDACTED]", str(exc))
    return text[:220]


def _emit_rate_limit_to_ui(
    *,
    wait_seconds: float,
    cycle: int,
    max_cycles: int,
    error_text: str,
    node_name: str = "llm",
) -> None:
    msg = (
        f"Groq rate limit reached ({error_text}). "
        f"Waiting {wait_seconds:.1f}s before retrying (attempt {cycle + 1}/{max_cycles})..."
    )
    try:
        from langgraph.config import get_stream_writer

        writer = get_stream_writer()
        writer(
            {
                "type": "warning",
                "data": {"code": "rate_limit_wait", "message": msg, "node": node_name},
            }
        )
        writer(
            {
                "type": "status.text",
                "data": {
                    "text": f"Groq limit reached — waiting {wait_seconds:.1f}s then retrying...",
                    "node": node_name,
                },
            }
        )
    except Exception:
        pass


def _emit_rate_limit_recovered_to_ui(
    *,
    attempts: int,
    max_cycles: int,
    model_name: str,
    node_name: str = "llm",
) -> None:
    msg = (
        f"Rate limit retry succeeded on attempt {attempts}/{max_cycles + 1} "
        f"using {model_name} — continuing."
    )
    try:
        from langgraph.config import get_stream_writer

        writer = get_stream_writer()
        writer(
            {
                "type": "warning",
                "data": {"code": "rate_limit_recovered", "message": msg, "node": node_name},
            }
        )
        writer(
            {
                "type": "status.text",
                "data": {
                    "text": f"Recovered from rate limit using {model_name}.",
                    "node": node_name,
                },
            }
        )
    except Exception:
        pass


def build_chat_model(
    tier: ModelTier = "primary",
    *,
    settings: Settings,
    temperature: float = 0.0,
    timeout: float = 30.0,
    max_tokens: int | None = None,
    api_key: SecretStr | None = None,
) -> BaseChatModel:
    """Instantiate a Groq chat model for the requested tier."""
    model_map: dict[ModelTier, str] = {
        "fast": settings.llm_model_fast,
        "primary": settings.llm_model_primary,
        "fallback": settings.llm_model_fallback,
    }
    selected = model_map[tier]
    reasoning_effort = "low" if tier in ("fast", "fallback") else None
    keys = settings.get_groq_api_keys()
    resolved_key = api_key or (keys[0] if keys else settings.groq_api_key)
    return ChatGroq(
        model=selected,
        api_key=resolved_key,
        temperature=temperature,
        max_retries=0,
        timeout=timeout,
        max_tokens=max_tokens,
        reasoning_effort=reasoning_effort,
    )


def is_rate_limit_error(exc: Exception) -> bool:
    """Return True when an exception indicates a 429, TPM/OTPM/RPM quota, or token-limit error."""
    msg = f"{type(exc).__name__}: {exc}".lower()
    markers = (
        "429",
        "rate_limit_exceeded",
        "rate limit",
        "ratelimit",
        "too many requests",
        "tokens per minute",
        "otpm",
        "tpm",
        "rpm",
        "request too large",
        "output tokens exceed",
        "resource_exhausted",
    )
    return any(m in msg for m in markers)


def is_output_limit_error(exc: Exception) -> bool:
    """Return True when Groq rejected the call due to expected output tokens exceeding OTPM."""
    msg = str(exc).lower()
    return any(
        m in msg for m in ("otpm", "output tokens exceed", "reduce max_tokens", "request too large")
    )


def is_tool_validation_error(exc: Exception) -> bool:
    """Return True when Groq rejected tool-call output or failed to invoke a required tool."""
    msg = str(exc).lower()
    return any(
        m in msg
        for m in (
            "tool call validation failed",
            "tool_use_failed",
            "did not match schema",
            "failed_generation",
            "tool choice is required",
            "did not call a tool",
            "failed to parse tool call arguments",
            "tool call arguments",
        )
    )


def is_transient_error(exc: Exception) -> bool:
    """Return True for transient upstream 5xx, timeout, or connection errors."""
    msg = str(exc).lower()
    return any(
        m in msg
        for m in (
            "500",
            "502",
            "503",
            "504",
            "internal server error",
            "bad gateway",
            "service unavailable",
            "gateway timeout",
            "timeout",
            "timed out",
            "connection error",
            "overloaded",
        )
    )


def parse_retry_after_seconds(
    exc: Exception,
    *,
    default_seconds: float = 2.0,
    max_seconds: float = 20.0,
) -> float:
    """Extract wait duration from a Groq rate-limit error message, bounded to max_seconds."""
    text = str(exc)
    match = _RETRY_MIN_SEC_RE.search(text)
    if match:
        mins = float(match.group(1) or 0.0)
        val = float(match.group(2))
        unit = (match.group(3) or "s").lower()
        seconds = (mins * 60.0) + (val / 1000.0 if unit == "ms" else val)
        return min(max(seconds + 0.5, 0.25), max_seconds)
    return min(default_seconds, max_seconds)


def _with_max_tokens(model: BaseChatModel, max_tokens: int | None) -> BaseChatModel:
    if max_tokens is None or not isinstance(model, ChatGroq):
        return model
    current = getattr(model, "max_tokens", None)
    if current is not None and current <= max_tokens:
        return model
    return model.model_copy(update={"max_tokens": max_tokens})


def _secret_key_value(secret: SecretStr | None) -> str:
    if secret is None:
        return ""
    return secret.get_secret_value().strip()


def _expand_candidates(
    models: Sequence[BaseChatModel | None],
    *,
    extra_api_keys: Sequence[SecretStr] = (),
) -> tuple[list[BaseChatModel], bool]:
    """Deduplicate models and expand across Groq rotation models and API keys."""
    candidates: list[BaseChatModel] = []
    seen_ids: set[int] = set()
    seen_groq_pairs: set[tuple[str, str]] = set()
    groq_anchor: ChatGroq | None = None
    groq_keys: list[SecretStr] = []
    seen_key_vals: set[str] = set()

    for k in extra_api_keys:
        kv = _secret_key_value(k)
        if kv and kv not in seen_key_vals:
            seen_key_vals.add(kv)
            groq_keys.append(k)

    for m in models:
        if m is None:
            continue
        if isinstance(m, ChatGroq):
            if groq_anchor is None:
                groq_anchor = m
            name = str(getattr(m, "model_name", ""))
            kv = _secret_key_value(m.groq_api_key)
            if kv and kv not in seen_key_vals:
                seen_key_vals.add(kv)
                if m.groq_api_key is not None:
                    groq_keys.append(m.groq_api_key)
            pair = (name, kv)
            if pair in seen_groq_pairs:
                continue
            seen_groq_pairs.add(pair)
            candidates.append(m)
        else:
            if id(m) in seen_ids:
                continue
            seen_ids.add(id(m))
            candidates.append(m)

    if groq_anchor is not None:
        if not groq_keys and groq_anchor.groq_api_key is not None:
            groq_keys.append(groq_anchor.groq_api_key)
        for key in groq_keys:
            kv = _secret_key_value(key)
            for alt_name in GROQ_ROTATION_MODELS:
                pair = (alt_name, kv)
                if pair in seen_groq_pairs:
                    continue
                seen_groq_pairs.add(pair)
                candidates.append(
                    ChatGroq(
                        model=alt_name,
                        api_key=key,
                        temperature=getattr(groq_anchor, "temperature", 0.0) or 0.0,
                        max_retries=0,
                        timeout=getattr(groq_anchor, "request_timeout", 30.0) or 30.0,
                        reasoning_effort=getattr(groq_anchor, "reasoning_effort", None),
                    )
                )

    return candidates, groq_anchor is not None


def invoke_with_model_fallback[T](
    models: Sequence[BaseChatModel | None],
    call_fn: Callable[[BaseChatModel], T],
    *,
    extra_api_keys: Sequence[SecretStr] = (),
    max_wait_cycles: int = 4,
    max_sleep_seconds: float = 30.0,
    sleep_fn: Callable[[float], None] = time.sleep,
    on_wait: Callable[[dict[str, Any]], None] | None = None,
    on_recovered: Callable[[dict[str, Any]], None] | None = None,
    node_name: str = "llm",
) -> T:
    """Invoke call_fn across models/keys with Groq rate-limit waits and live UI notices."""
    candidates, has_groq = _expand_candidates(models, extra_api_keys=extra_api_keys)
    if not candidates:
        raise RuntimeError("No chat models configured")

    max_tokens_clamp: int | None = None
    last_error: Exception | None = None
    had_rate_limit_wait = False

    for cycle in range(max_wait_cycles + 1):
        cycle_rate_limited = False
        longest_wait = 0.0

        for candidate in candidates:
            model_to_use = _with_max_tokens(candidate, max_tokens_clamp)
            try:
                result = call_fn(model_to_use)
                if had_rate_limit_wait:
                    model_label = str(getattr(candidate, "model_name", type(candidate).__name__))
                    if on_recovered is not None:
                        on_recovered(
                            {
                                "attempts": cycle + 1,
                                "max_cycles": max_wait_cycles,
                                "model_name": model_label,
                                "node": node_name,
                            }
                        )
                    else:
                        _emit_rate_limit_recovered_to_ui(
                            attempts=cycle + 1,
                            max_cycles=max_wait_cycles,
                            model_name=model_label,
                            node_name=node_name,
                        )
                return result
            except Exception as exc:
                last_error = exc
                model_label = getattr(candidate, "model_name", type(candidate).__name__)
                if is_rate_limit_error(exc):
                    cycle_rate_limited = True
                    had_rate_limit_wait = True
                    if is_output_limit_error(exc):
                        max_tokens_clamp = 768
                    parsed_wait = parse_retry_after_seconds(
                        exc,
                        default_seconds=15.0 if has_groq else 0.0,
                        max_seconds=max_sleep_seconds,
                    )
                    if not has_groq and _RETRY_MIN_SEC_RE.search(str(exc)) is None:
                        parsed_wait = 0.0
                    longest_wait = max(longest_wait, parsed_wait)
                    _safe_log(
                        "warning",
                        "groq_rate_limit_rotating_model",
                        failed_model=model_label,
                        cycle=cycle,
                        wait_s=parsed_wait,
                        error=_redact_error_text(exc),
                    )
                    continue

                if is_transient_error(exc):
                    cycle_rate_limited = True
                    longest_wait = max(longest_wait, min(1.5, max_sleep_seconds))

                _safe_log(
                    "warning",
                    "llm_invocation_failed_trying_next",
                    failed_model=model_label,
                    error_type=type(exc).__name__,
                )

        if not cycle_rate_limited or cycle >= max_wait_cycles:
            break
        if longest_wait > 0:
            error_summary = _redact_error_text(last_error)
            _safe_log(
                "info",
                "groq_rate_limit_cooldown_wait",
                wait_seconds=longest_wait,
                cycle=cycle,
            )
            if on_wait is not None:
                on_wait(
                    {
                        "wait_seconds": longest_wait,
                        "cycle": cycle,
                        "max_cycles": max_wait_cycles,
                        "error": error_summary,
                        "node": node_name,
                    }
                )
            else:
                _emit_rate_limit_to_ui(
                    wait_seconds=longest_wait,
                    cycle=cycle,
                    max_cycles=max_wait_cycles,
                    error_text=error_summary,
                    node_name=node_name,
                )
            sleep_fn(longest_wait)

    raise RuntimeError(str(last_error) if last_error else "All LLM candidates failed")


def invoke_structured_with_fallback[S: BaseModel](
    models: Sequence[BaseChatModel | None],
    schema: type[S],
    messages: Sequence[BaseMessage],
    *,
    extra_api_keys: Sequence[SecretStr] = (),
    max_wait_cycles: int = 4,
    max_sleep_seconds: float = 30.0,
    sleep_fn: Callable[[float], None] = time.sleep,
    on_wait: Callable[[dict[str, Any]], None] | None = None,
    on_recovered: Callable[[dict[str, Any]], None] | None = None,
    node_name: str = "llm",
) -> S:
    """Invoke structured output via Groq json_schema, json_mode/tool fallbacks, and 429 rotation."""

    def _validate(raw: Any) -> S:
        return raw if isinstance(raw, schema) else schema.model_validate(raw)

    def _call(model: BaseChatModel) -> S:
        if not isinstance(model, ChatGroq):
            raw = model.with_structured_output(schema).invoke(list(messages))
            return _validate(raw)

        # On Groq (gpt-oss-20b / gpt-oss-120b), prefer native json_schema over
        # function_calling to avoid tool-call JSON argument parsing/validation failures.
        try:
            return _validate(
                model.with_structured_output(schema, method="json_schema").invoke(list(messages))
            )
        except Exception as schema_exc:
            if is_rate_limit_error(schema_exc):
                raise
            _safe_log(
                "warning",
                "groq_json_schema_falling_back_to_json_mode",
                model=getattr(model, "model_name", "ChatGroq"),
                schema=schema.__name__,
                error=str(schema_exc)[:200],
            )

        try:
            from langchain_core.output_parsers import PydanticOutputParser

            format_instructions = PydanticOutputParser(
                pydantic_object=schema
            ).get_format_instructions()
            json_msgs = [
                SystemMessage(
                    content=(
                        f"Return ONLY valid JSON matching the {schema.__name__} schema. "
                        "Use [] for empty arrays, never null.\n\n"
                        f"{format_instructions}"
                    )
                ),
                *messages,
            ]
            return _validate(
                model.with_structured_output(schema, method="json_mode").invoke(json_msgs)
            )
        except Exception as json_exc:
            if is_rate_limit_error(json_exc):
                raise
            _safe_log(
                "warning",
                "groq_json_mode_falling_back_to_function_calling",
                model=getattr(model, "model_name", "ChatGroq"),
                schema=schema.__name__,
                error=str(json_exc)[:200],
            )

        return _validate(
            model.with_structured_output(schema, method="function_calling").invoke(list(messages))
        )

    return invoke_with_model_fallback(
        models,
        _call,
        extra_api_keys=extra_api_keys,
        max_wait_cycles=max_wait_cycles,
        max_sleep_seconds=max_sleep_seconds,
        sleep_fn=sleep_fn,
        on_wait=on_wait,
        on_recovered=on_recovered,
        node_name=node_name,
    )
