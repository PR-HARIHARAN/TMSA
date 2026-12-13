"""Graph tests for P2 control flow and human-in-the-loop pause/resume."""

from __future__ import annotations

from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.types import Command

from talent_scout.cli import run_interactive
from talent_scout.graph import build_graph
from talent_scout.models.request import ClarificationResponse, HiringRequest, RequestAssessment
from talent_scout.persistence import build_checkpointer
from talent_scout.state import AgentInput


def test_clear_request_skips_interrupt() -> None:
    graph = build_graph(checkpointer=build_checkpointer("memory"))
    config: RunnableConfig = {"configurable": {"thread_id": "clear-1"}}
    req = HiringRequest(role="Data Analyst", location="Bangalore")
    initial_input: AgentInput = {"request": req}

    result = graph.invoke(initial_input, config=config)

    assert "__interrupt__" not in result
    assert result["brief"] is not None
    assert "Data Analyst" in result["brief"].summary


def test_ambiguous_request_pauses_and_resumes_on_same_thread() -> None:
    graph = build_graph(checkpointer=build_checkpointer("memory"))
    config: RunnableConfig = {"configurable": {"thread_id": "ambig-1"}}
    req = HiringRequest(role="Engineer", location="Texas")
    initial_input: AgentInput = {"request": req}

    paused = graph.invoke(initial_input, config=config)
    assert "__interrupt__" in paused
    payload = paused["__interrupt__"][0].value
    assert len(payload["questions"]) == 2
    assert payload["round"] == 1

    resume_data = ClarificationResponse(
        answers=["Backend Software Engineer", "Austin"],
        role="Backend Software Engineer",
        location="Austin",
    )
    resumed = graph.invoke(Command(resume=resume_data.model_dump()), config=config)

    assert "__interrupt__" not in resumed
    assert resumed["brief"] is not None
    assert "Backend Software Engineer" in resumed["brief"].summary
    assert any("Clarification rounds: 1" in note for note in resumed["brief"].run_notes)


def test_vague_answers_cap_at_two_rounds_and_record_assumptions() -> None:
    graph = build_graph(checkpointer=build_checkpointer("memory"))
    config: RunnableConfig = {"configurable": {"thread_id": "vague-1"}}
    req = HiringRequest(role="Engineer", location="Texas")
    initial_input: AgentInput = {"request": req}

    r1 = graph.invoke(initial_input, config=config)
    assert "__interrupt__" in r1

    # Round 1: still vague
    r2 = graph.invoke(
        Command(
            resume=ClarificationResponse(
                answers=["Still any engineer", "Anywhere in Texas"]
            ).model_dump()
        ),
        config=config,
    )
    assert "__interrupt__" in r2
    assert r2["__interrupt__"][0].value["round"] == 2

    # Round 2: still vague -> hits cap (2) and proceeds with recorded assumptions
    r3 = graph.invoke(
        Command(resume=ClarificationResponse(answers=["Not sure", "Statewide"]).model_dump()),
        config=config,
    )
    assert "__interrupt__" not in r3
    assert r3["brief"] is not None
    assert any("Assumption:" in note for note in r3["brief"].run_notes)


def test_unknown_thread_has_empty_checkpoint_state() -> None:
    graph = build_graph(checkpointer=build_checkpointer("memory"))
    snapshot = graph.get_state({"configurable": {"thread_id": "nonexistent-thread"}})
    assert snapshot.values == {}
    assert snapshot.next == ()


def test_cli_runner_handles_clear_and_ambiguous_flows() -> None:
    clear_logs: list[str] = []
    clear_res = run_interactive(
        HiringRequest(role="Data Analyst", location="Bangalore"),
        thread_id="cli-clear",
        output_fn=clear_logs.append,
    )
    assert clear_res["brief"] is not None
    assert not any("[Pause" in line for line in clear_logs)

    answers = iter(["Backend Python Engineer", "Austin, TX"])
    ambig_logs: list[str] = []
    ambig_res = run_interactive(
        HiringRequest(role="Engineer", location="Texas"),
        thread_id="cli-ambig",
        input_fn=lambda _: next(answers),
        output_fn=ambig_logs.append,
    )
    assert ambig_res["brief"] is not None
    assert any("[Pause round 1]" in line for line in ambig_logs)
    assert "Backend Python Engineer" in ambig_res["brief"].summary


class _FakeAssessModel(BaseChatModel):
    fail: bool = False
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "fake-assess"

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        parent = self

        class _Runner(Runnable[Any, Any]):
            def invoke(self, input: Any, config: Any = None, **kw: Any) -> Any:
                parent.calls += 1
                if parent.fail:
                    raise RuntimeError("LLM unavailable")
                text = str(input)
                if "- role: 'Junior Developer'" in text and "- location: 'Bay Area'" in text:
                    return RequestAssessment(
                        is_clear=False,
                        ambiguous_fields=["role", "location"],
                        questions=[
                            "Which stack for Junior Developer (Frontend, Backend, Full Stack)?",
                            "Which city in the Bay Area (e.g., San Francisco, San Jose)?",
                        ],
                        reason="Subtle ambiguity caught by LLM.",
                    )
                return RequestAssessment(is_clear=True)

        return _Runner()

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok"))])


def test_hybrid_assess_catches_subtle_llm_ambiguity_and_skips_llm_on_traps() -> None:
    model = _FakeAssessModel()
    graph = build_graph(checkpointer=build_checkpointer("memory"), assess_model=model)

    # Layer 1 deterministic trap ("Engineer, Texas") should NOT invoke LLM
    cfg_trap: RunnableConfig = {"configurable": {"thread_id": "trap-no-llm"}}
    paused_trap = graph.invoke(
        {"request": HiringRequest(role="Engineer", location="Texas")},
        config=cfg_trap,
    )
    assert "__interrupt__" in paused_trap
    assert model.calls == 0

    # Layer 2 LLM catches subtle ambiguity ("Junior Developer, Bay Area")
    cfg_llm: RunnableConfig = {"configurable": {"thread_id": "subtle-llm"}}
    paused_llm = graph.invoke(
        {"request": HiringRequest(role="Junior Developer", location="Bay Area")},
        config=cfg_llm,
    )
    assert "__interrupt__" in paused_llm
    assert model.calls == 1
    assert "Bay Area" in paused_llm["__interrupt__"][0].value["questions"][1]

    resumed = graph.invoke(
        Command(
            resume=ClarificationResponse(
                answers=["Backend Python Developer", "San Francisco"],
                role="Backend Python Developer",
                location="San Francisco",
            ).model_dump()
        ),
        config=cfg_llm,
    )
    assert "__interrupt__" not in resumed
    assert resumed["brief"] is not None


def test_hybrid_assess_falls_back_gracefully_when_llm_fails() -> None:
    broken = _FakeAssessModel(fail=True)
    graph = build_graph(checkpointer=build_checkpointer("memory"), assess_model=broken)
    cfg: RunnableConfig = {"configurable": {"thread_id": "assess-fallback"}}

    res = graph.invoke(
        {"request": HiringRequest(role="Data Analyst", location="London")},
        config=cfg,
    )
    assert "__interrupt__" not in res
    assert res["brief"] is not None
    assert broken.calls == 1


def test_assess_replaces_salary_question_with_experience_years() -> None:
    from talent_scout.llm.prompts.assess import ASSESS_SYSTEM_PROMPT

    assert "NEVER ask about salary range" in ASSESS_SYSTEM_PROMPT
    assert "years of experience" in ASSESS_SYSTEM_PROMPT

    class _SalaryAskingAssessModel(BaseChatModel):
        @property
        def _llm_type(self) -> str:
            return "salary-asking"

        def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
            class _Runner(Runnable[Any, Any]):
                def invoke(self, input: Any, config: Any = None, **kw: Any) -> Any:
                    return RequestAssessment(
                        is_clear=False,
                        ambiguous_fields=["role"],
                        questions=[
                            "Which specific engineering stack are you hiring for?",
                            "What is the expected salary range or currency for this position?",
                        ],
                        reason="Need specialization.",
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

    graph = build_graph(
        checkpointer=build_checkpointer("memory"),
        assess_model=_SalaryAskingAssessModel(),
    )
    cfg: RunnableConfig = {"configurable": {"thread_id": "no-salary-q"}}
    paused = graph.invoke(
        {"request": HiringRequest(role="Software Developer", location="Bangalore")},
        config=cfg,
    )
    assert "__interrupt__" in paused
    qs = paused["__interrupt__"][0].value["questions"]
    assert all("salary" not in q.lower() and "currency" not in q.lower() for q in qs)
    assert any("years of experience" in q.lower() for q in qs)


def test_clarification_updates_senior_engineer_role_and_experience_from_answers() -> None:
    graph = build_graph(
        checkpointer=build_checkpointer("memory"),
        approve_plan_enabled=True,
    )
    cfg: RunnableConfig = {"configurable": {"thread_id": "senior-eng-clarify"}}
    paused = graph.invoke(
        {"request": HiringRequest(role="Senior Engineer", location="Bangalore")},
        config=cfg,
    )
    assert "__interrupt__" in paused
    qs = paused["__interrupt__"][0].value["questions"]
    # Location is already known (Bangalore), so should NOT ask for location again
    assert len(qs) == 1
    assert "Senior Engineer" in qs[0]

    # Answer ONLY in plain answers[] without structured overrides
    plan_pause = graph.invoke(
        Command(resume=ClarificationResponse(answers=["Backend Engineer"]).model_dump()),
        config=cfg,
    )
    assert "__interrupt__" in plan_pause
    plan_payload = plan_pause["__interrupt__"][0].value["plan"]
    assert plan_payload["role"] == "Backend Engineer"
    assert plan_payload["title_variants"][0] == "Backend Engineer"
    assert plan_payload["location"] == "Bangalore"
