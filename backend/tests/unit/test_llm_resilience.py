"""Unit tests for Groq rate-limit handling, model rotation, and cooldown waits."""

from __future__ import annotations

from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_groq import ChatGroq
from pydantic import SecretStr

from talent_scout.llm.factory import (
    _expand_candidates,
    invoke_with_model_fallback,
    is_output_limit_error,
    is_rate_limit_error,
    parse_retry_after_seconds,
)


class _DummyModel(BaseChatModel):
    label: str

    @property
    def _llm_type(self) -> str:
        return "dummy"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=self.label))])


def test_rate_limit_error_detection_and_wait_parsing() -> None:
    otpm_err = RuntimeError(
        "Error code: 429 - {'error': {'message': 'Request too large for model "
        "`qwen/qwen3.8-27b` on output tokens per minute (OTPM): Limit 1000, Requested 1029.', "
        "'type': 'tokens', 'code': 'rate_limit_exceeded'}}"
    )
    assert is_rate_limit_error(otpm_err) is True
    assert is_output_limit_error(otpm_err) is True

    wait_err = RuntimeError("429 rate_limit_exceeded: Please try again in 3.5s")
    assert parse_retry_after_seconds(wait_err) == 4.0

    min_wait_err = RuntimeError("429 rate_limit_exceeded: Please try again in 1m10s")
    assert parse_retry_after_seconds(min_wait_err, max_seconds=20.0) == 20.0


def test_invoke_rotates_models_on_429_and_waits_between_cycles() -> None:
    m1 = _DummyModel(label="primary")
    m2 = _DummyModel(label="fallback")
    slept: list[float] = []
    calls: list[str] = []

    def call_fn(m: BaseChatModel) -> str:
        lbl = getattr(m, "label", "unknown")
        calls.append(lbl)
        if len(calls) <= 2:
            raise RuntimeError("429 rate_limit_exceeded: Please try again in 1.5s")
        return f"ok:{lbl}"

    result = invoke_with_model_fallback(
        (m1, m2),
        call_fn,
        max_wait_cycles=2,
        sleep_fn=slept.append,
    )
    assert result == "ok:primary"
    assert calls == ["primary", "fallback", "primary"]
    assert slept == [2.0]


def test_expand_candidates_adds_groq_rotation_models_without_duplicates() -> None:
    anchor = ChatGroq(model="openai/gpt-oss-120b", api_key=SecretStr("gsk_test_key"))
    expanded, has_groq = _expand_candidates((anchor,))
    assert has_groq is True
    names = [getattr(m, "model_name", "") for m in expanded]
    assert names == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
