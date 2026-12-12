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
    assert fake.calls == ["function_calling", "json_schema"]
    assert res.extractions[0].skills == []


def test_tool_choice_required_error_falls_back_to_json_mode() -> None:
    tool_choice_err = RuntimeError("Tool choice is required, but model did not call a tool")
    assert is_tool_validation_error(tool_choice_err)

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
                        raise tool_choice_err
                    if method == "json_schema":
                        raise RuntimeError("json_schema unsupported")
                    return BatchExtractionResult.model_validate(
                        {"extractions": [{"posting_id": "p-2", "relevant": True, "skills": []}]}
                    )

            return _Runner()

    fake = _FakeGroq(model="openai/gpt-oss-20b", api_key=SecretStr("gsk_test_key"))
    res = invoke_structured_with_fallback(
        (fake,),
        BatchExtractionResult,
        [HumanMessage(content="extract")],
    )
    assert fake.calls == ["function_calling", "json_schema", "json_mode"]
    assert res.extractions[0].posting_id == "p-2"


def test_transient_error_retries_after_short_cooldown() -> None:
    from talent_scout.llm.factory import is_transient_error

    assert is_transient_error(RuntimeError("503 Service Unavailable"))
    assert is_transient_error(RuntimeError("Request timed out"))

    sleeps: list[float] = []
    attempts = {"count": 0}
    m1 = _DummyModel(label="m1")

    def _call(m: BaseChatModel) -> str:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("503 Service Unavailable")
        return "recovered"

    assert invoke_with_model_fallback((m1,), _call, sleep_fn=sleeps.append) == "recovered"
    assert sleeps == [1.5]


def test_fetch_postings_falls_back_to_deterministic_when_llm_fails() -> None:
    from typing import cast

    from talent_scout.graph.nodes.fetch import make_fetch_postings_node
    from talent_scout.models.request import HiringRequest, SearchPlan
    from talent_scout.state import AgentState, RunMeta
    from talent_scout.tools.adzuna import AdzunaClient

    class _NoToolModel(BaseChatModel):
        @property
        def _llm_type(self) -> str:
            return "no-tool"

        def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, Any]:
            class _FailRunner(Runnable[Any, Any]):
                def invoke(self, input: Any, config: Any = None, **kw: Any) -> Any:
                    raise RuntimeError("Tool choice is required, but model did not call a tool")

            return _FailRunner()

        def _generate(
            self,
            messages: list[BaseMessage],
            stop: list[str] | None = None,
            run_manager: Any = None,
            **kwargs: Any,
        ) -> ChatResult:
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok"))])

    client = AdzunaClient(mode="replay")
    node = make_fetch_postings_node(client, chat_model=_NoToolModel(), min_relevant=5)
    state = cast(
        AgentState,
        {
            "request": HiringRequest(role="Data Analyst", location="London"),
            "plan": SearchPlan(title_variants=["Data Analyst"], country="gb", location="London"),
            "postings": [],
            "retries_used": 0,
            "run_meta": RunMeta(run_id="r-1", thread_id="t-1"),
        },
    )
    out = node(state)
    assert len(out["postings"]) > 0
    assert any("falling back to deterministic search" in w for w in out["warnings"])
