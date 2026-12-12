"""Unit tests for Groq rate-limit handling, model rotation, and cooldown waits."""

from __future__ import annotations

from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_groq import ChatGroq
from pydantic import Field, SecretStr

from talent_scout.llm.factory import (
    _expand_candidates,
    invoke_structured_with_fallback,
    invoke_with_model_fallback,
    is_output_limit_error,
    is_rate_limit_error,
    is_tool_validation_error,
    parse_retry_after_seconds,
)
from talent_scout.models.analysis import BatchExtractionResult, PostingExtraction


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


def test_posting_extraction_coerces_null_skills_and_tool_validation_fallback() -> None:
    coerced = PostingExtraction.model_validate(
        {"posting_id": "p-1", "relevant": True, "skills": None}
    )
    assert coerced.skills == []

    err = RuntimeError(
        "Tool call validation failed: parameters for tool BatchExtractionResult "
        "did not match schema: errors: [`/extractions/3/skills`: expected array, but got null]"
    )
    assert is_tool_validation_error(err) is True

    class _FakeGroq(ChatGroq):
        calls: list[str] = Field(default_factory=list)

        def with_structured_output(  # type: ignore[override]
            self, schema: Any, **kwargs: Any
        ) -> Runnable[Any, Any]:
            method = str(kwargs.get("method", "function_calling"))
            calls_ref = self.calls

            class _Runner(Runnable[Any, Any]):
                def invoke(self, input: Any, config: Any = None, **kw: Any) -> Any:
                    calls_ref.append(method)
                    if method == "function_calling":
                        raise err
                    return BatchExtractionResult.model_validate(
                        {"extractions": [{"posting_id": "p-1", "relevant": True, "skills": None}]}
                    )

            return _Runner()

    fake = _FakeGroq(model="openai/gpt-oss-20b", api_key=SecretStr("gsk_test_key"))
    res = invoke_structured_with_fallback(
        (fake,),
        BatchExtractionResult,
        [HumanMessage(content="extract")],
    )
    assert fake.calls == ["function_calling", "json_mode"]
    assert res.extractions[0].skills == []
