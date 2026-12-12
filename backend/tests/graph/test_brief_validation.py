"""Graph tests for P5 structured brief synthesis, fallback model, and validator."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableConfig

from talent_scout.graph import build_graph
from talent_scout.graph.nodes.brief import validate_brief
from talent_scout.llm.prompts.brief import BriefDraft
from talent_scout.models.analysis import MarketStats
from talent_scout.models.brief import Insight, MarketBrief, Recommendation
from talent_scout.models.request import HiringRequest
from talent_scout.persistence import build_checkpointer
from talent_scout.state import AgentInput, AgentState, RunMeta
from talent_scout.tools.adzuna import AdzunaClient
from talent_scout.tools.replay import ReplayStore


class _BrokenBriefModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "broken-brief"

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        class _Runner(Runnable[Any, Any]):
            def invoke(self, input: Any, config: Any = None, **kw: Any) -> Any:
                raise ValueError("Malformed structured output")

        return _Runner()

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="bad"))])


class _ValidFallbackBriefModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "valid-fallback-brief"

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        class _Runner(Runnable[Any, Any]):
            def invoke(self, input: Any, config: Any = None, **kw: Any) -> Any:
                return BriefDraft(
                    summary=(
                        "Fallback model synthesized the market brief. "
                        "Data Analyst demand in London is supported by captured postings."
                    ),
                    demand_claim="Captured postings show active demand.",
                    compensation_claim="Disclosed salaries span mid-to-senior bands.",
                    skill_claim="SQL and BI tools appear in job snippets.",
                    recommendations=[
                        Recommendation(
                            target_title="Data Analyst",
                            salary_band="GBP 47,875 - 160,875",
                            top_skills=["SQL", "Power BI"],
                        )
                    ],
                    outlook_reason="Outlook reflects demand-side posting volume and transparency.",
                )

        return _Runner()

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok"))])


def test_validator_catches_corrupted_number_and_wrong_outlook() -> None:
    stats = MarketStats(total_fetched=10, total_relevant=9, disclosed_salary_count=6)
    corrupted_brief = MarketBrief(
        summary="Only one sentence",
        insights=[
            Insight(
                topic="Demand & Volume",
                claim="Fake 999 postings",
                confidence="High",
                n_postings=999,
                evidence_ids=["1"],
            )
        ],
        recommendations=[],
        outlook="Favourable",  # mismatches deterministic outlook
        outlook_reason="line1\nline2",
        run_notes=[],
    )
    state: AgentState = {
        "request": HiringRequest(role="Data Analyst", location="London"),
        "assessment": None,
        "questions": [],
        "answers": [],
        "clarify_rounds": 0,
        "assumptions": [],
        "plan": None,
        "postings": [],
        "retries_used": 0,
        "fetch_log": [],
        "insufficient": True,
        "batch_results": [],
        "stats": stats,
        "brief": corrupted_brief,
        "validation_errors": [],
        "brief_attempts": 1,
        "warnings": [],
        "run_meta": RunMeta(run_id="r1"),
    }
    res = validate_brief(state)
    errors = res["validation_errors"]
    assert any("999" in e for e in errors)
    assert any("Outlook" in e for e in errors)
    assert any("Thin-data" in e for e in errors)


def test_brief_fallback_model_succeeds_when_primary_fails() -> None:
    client = AdzunaClient(mode="replay")
    graph = build_graph(
        checkpointer=build_checkpointer("memory"),
        adzuna_client=client,
        brief_model=_BrokenBriefModel(),
        fallback_model=_ValidFallbackBriefModel(),
        min_relevant=5,
    )
    config: RunnableConfig = {"configurable": {"thread_id": "brief-fallback"}}
    initial: AgentInput = {"request": HiringRequest(role="Data Analyst", location="London")}

    result = graph.invoke(initial, config=config)
    brief = result["brief"]
    assert brief is not None
    assert "Fallback model synthesized" in brief.summary
    assert brief.evidence_index
    assert "The Adzuna API" in brief.attribution


def test_thin_data_brief_flags_caveat_explicitly(tmp_path: Path) -> None:
    client = AdzunaClient(mode="replay", replay_store=ReplayStore(fixtures_dir=tmp_path))
    graph = build_graph(
        checkpointer=build_checkpointer("memory"),
        adzuna_client=client,
        min_relevant=15,
    )
    config: RunnableConfig = {"configurable": {"thread_id": "thin-brief"}}
    result = graph.invoke(
        {"request": HiringRequest(role="Quantum Compiler Lead", location="Austin, TX")},
        config=config,
    )
    brief = result["brief"]
    assert brief is not None
    assert brief.outlook == "Hard to fill"
    assert "thin" in brief.summary.lower()
    assert any("thin-data caveat" in n.lower() for n in brief.run_notes)


def test_summary_sentence_counter_ignores_decimals_and_clamps_verbose_drafts() -> None:
    from talent_scout.graph.nodes.brief import _clamp_summary_sentences, _split_sentences

    summary_with_decimals = (
        "There are 40 relevant U.S. roles at a 62.5% disclosure rate. "
        "Median salary is $85.5k across top employers. "
        "SQL and Python lead hiring demand."
    )
    assert len(_split_sentences(summary_with_decimals)) == 3

    verbose = "One. Two. Three. Four. Five."
    clamped = _clamp_summary_sentences(verbose, insufficient=False)
    assert len(_split_sentences(clamped)) == 3
