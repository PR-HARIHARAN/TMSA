"""Hardening tests: SQLite restart-resume, input validation, and brief traceability."""

from __future__ import annotations

from pathlib import Path

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from pydantic import ValidationError

from talent_scout.analysis.stats import compute_market_stats
from talent_scout.graph import build_graph
from talent_scout.models.request import ClarificationResponse, HiringRequest
from talent_scout.persistence import build_checkpointer
from talent_scout.tools.adzuna import AdzunaClient


def test_sqlite_restart_resume_survives_new_graph_instance(tmp_path: Path) -> None:
    db_file = tmp_path / "checkpoints.sqlite"
    thread_id = "restart-resume-1"
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}

    # Process 1: start and pause
    saver1 = build_checkpointer("sqlite", sqlite_path=str(db_file))
    graph1 = build_graph(
        checkpointer=saver1,
        adzuna_client=AdzunaClient(mode="replay"),
        min_relevant=5,
    )
    paused = graph1.invoke(
        {"request": HiringRequest(role="Engineer", location="Texas")},
        config=config,
    )
    assert "__interrupt__" in paused
    # Simulate process shutdown by dropping references
    del graph1
    del saver1

    # Process 2: brand new checkpointer + graph on same SQLite file & thread_id
    saver2 = build_checkpointer("sqlite", sqlite_path=str(db_file))
    graph2 = build_graph(
        checkpointer=saver2,
        adzuna_client=AdzunaClient(mode="replay"),
        min_relevant=5,
    )
    resumed = graph2.invoke(
        Command(
            resume=ClarificationResponse(
                answers=["Data Analyst", "London"],
                role="Data Analyst",
                location="London",
            ).model_dump()
        ),
        config=config,
    )
    assert "__interrupt__" not in resumed
    assert resumed["brief"] is not None
    assert "Data Analyst" in resumed["brief"].summary


@pytest.mark.parametrize(
    ("role", "location"),
    [
        ("   ", "London"),
        ("!!!???", "London"),
        ("Data\x00Analyst", "London"),
        ("A" * 201, "London"),
    ],
)
def test_hiring_request_rejects_garbage_and_oversized_inputs(role: str, location: str) -> None:
    if "\x00" in role:
        # Control char stripped leaves "DataAnalyst" (valid), so test pure control char
        with pytest.raises(ValidationError):
            HiringRequest(role="\x00\x01\x02", location=location)
    else:
        with pytest.raises(ValidationError):
            HiringRequest(role=role, location=location)


def test_brief_numbers_trace_exactly_to_stored_postings() -> None:
    graph = build_graph(
        checkpointer=build_checkpointer("memory"),
        adzuna_client=AdzunaClient(mode="replay"),
        min_relevant=5,
    )
    config: RunnableConfig = {"configurable": {"thread_id": "trace-1"}}
    res = graph.invoke(
        {"request": HiringRequest(role="Data Analyst", location="London")},
        config=config,
    )
    snap = graph.get_state(config)
    postings = snap.values["postings"]
    batches = snap.values["batch_results"]
    brief = res["brief"]
    assert brief is not None

    recomputed = compute_market_stats(
        postings=postings,
        batch_results=batches,
        title_variants=["Data Analyst"],
    )
    for ins in brief.insights:
        if ins.topic == "Demand & Volume":
            assert ins.n_postings == recomputed.total_relevant
        elif ins.topic == "Compensation":
            assert ins.n_postings == recomputed.disclosed_salary_count
        elif ins.topic.startswith("Top Skill ("):
            assert ins.n_postings == recomputed.top_skills[0][1]
        for eid in ins.evidence_ids:
            assert eid in brief.evidence_index
