"""Graph tests for P2 control flow and human-in-the-loop pause/resume."""

from __future__ import annotations

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from talent_scout.cli import run_interactive
from talent_scout.graph import build_graph
from talent_scout.models.request import ClarificationResponse, HiringRequest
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
