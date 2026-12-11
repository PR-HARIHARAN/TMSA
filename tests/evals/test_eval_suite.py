"""8-case offline evaluation suite for P6 hardening."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.types import Command

from talent_scout.graph import build_graph
from talent_scout.models.brief import MarketBrief
from talent_scout.models.request import ClarificationResponse, HiringRequest
from talent_scout.persistence import build_checkpointer
from talent_scout.tools.adzuna import AdzunaClient
from talent_scout.tools.limiter import CircuitBreaker
from talent_scout.tools.replay import ReplayStore, normalize_query_key


class _FivePageToolModel(BaseChatModel):
    _called: bool = False

    @property
    def _llm_type(self) -> str:
        return "eval-five-page"

    def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, AIMessage]:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if not self._called:
            self._called = True
            calls = [
                {
                    "name": "search_jobs",
                    "args": {
                        "what": "Data Analyst",
                        "where": "London",
                        "country": "gb",
                        "page": page,
                        "max_days_old": 30,
                        "results_per_page": 50,
                    },
                    "id": f"eval-tc-{page}",
                    "type": "tool_call",
                }
                for page in range(1, 6)
            ]
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(content="", tool_calls=calls))]
            )
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="done"))])


def _register_pages(
    store: ReplayStore,
    *,
    count: int,
    with_salary: bool = True,
) -> None:
    page_size = 50
    total_pages = (count + page_size - 1) // page_size
    for page in range(1, total_pages + 1):
        start = (page - 1) * page_size
        end = min(start + page_size, count)
        results = [
            {
                "id": f"ev-{idx}",
                "title": "Data Analyst",
                "company": {"display_name": f"Co {idx % 6}"},
                "location": {"display_name": "London"},
                "description": f"SQL and Python role #{idx}",
                "salary_min": 45000 if with_salary else None,
                "salary_max": 55000 if with_salary else None,
                "salary_is_predicted": "0",
                "created": "2026-12-01T00:00:00Z",
                "redirect_url": f"https://www.adzuna.co.uk/jobs/{idx}",
            }
            for idx in range(start, end)
        ]
        key = normalize_query_key(
            country="gb",
            what="Data Analyst",
            where="London",
            page=page,
            max_days_old=30,
            results_per_page=50,
        )
        store.register(key, {"count": count, "results": results})


@pytest.mark.parametrize(
    "case_name",
    [
        "clear",
        "ambiguous",
        "niche",
        "tiny_town",
        "vague_answer",
        "200_plus",
        "no_salary",
        "api_outage",
    ],
)
def test_eval_suite_all_cases_pass(case_name: str, tmp_path: Path) -> None:
    store = ReplayStore(fixtures_dir=tmp_path)
    config: RunnableConfig = {"configurable": {"thread_id": f"eval-{case_name}"}}

    if case_name == "clear":
        client = AdzunaClient(mode="replay")
        graph = build_graph(
            checkpointer=build_checkpointer("memory"),
            adzuna_client=client,
            min_relevant=5,
        )
        res = graph.invoke(
            {"request": HiringRequest(role="Data Analyst", location="London")},
            config=config,
        )
    elif case_name == "ambiguous":
        client = AdzunaClient(mode="replay")
        graph = build_graph(
            checkpointer=build_checkpointer("memory"),
            adzuna_client=client,
            min_relevant=5,
        )
        paused = graph.invoke(
            {"request": HiringRequest(role="Engineer", location="Texas")},
            config=config,
        )
        assert "__interrupt__" in paused
        res = graph.invoke(
            Command(
                resume=ClarificationResponse(
                    answers=["Data Analyst", "London"],
                    role="Data Analyst",
                    location="London",
                ).model_dump()
            ),
            config=config,
        )
    elif case_name == "niche":
        client = AdzunaClient(mode="replay", replay_store=store)
        graph = build_graph(checkpointer=build_checkpointer("memory"), adzuna_client=client)
        res = graph.invoke(
            {
                "request": HiringRequest(
                    role="Quantum Rust Compiler Architect", location="Austin, TX"
                )
            },
            config=config,
        )
    elif case_name == "tiny_town":
        client = AdzunaClient(mode="replay", replay_store=store)
        graph = build_graph(checkpointer=build_checkpointer("memory"), adzuna_client=client)
        res = graph.invoke(
            {"request": HiringRequest(role="Data Analyst", location="Aberystwyth")},
            config=config,
        )
    elif case_name == "vague_answer":
        client = AdzunaClient(mode="replay", replay_store=store)
        graph = build_graph(checkpointer=build_checkpointer("memory"), adzuna_client=client)
        graph.invoke({"request": HiringRequest(role="Engineer", location="Texas")}, config=config)
        graph.invoke(
            Command(resume=ClarificationResponse(answers=["Any", "Anywhere"]).model_dump()),
            config=config,
        )
        res = graph.invoke(
            Command(resume=ClarificationResponse(answers=["Still any", "Texas"]).model_dump()),
            config=config,
        )
    elif case_name == "200_plus":
        _register_pages(store, count=220, with_salary=True)
        client = AdzunaClient(mode="replay", replay_store=store)
        graph = build_graph(
            checkpointer=build_checkpointer("memory"),
            adzuna_client=client,
            fetch_model=_FivePageToolModel(),
        )
        res = graph.invoke(
            {"request": HiringRequest(role="Data Analyst", location="London")},
            config=config,
        )
        assert len(graph.get_state(config).values["batch_results"]) == 3
    elif case_name == "no_salary":
        _register_pages(store, count=20, with_salary=False)
        client = AdzunaClient(mode="replay", replay_store=store)
        graph = build_graph(checkpointer=build_checkpointer("memory"), adzuna_client=client)
        res = graph.invoke(
            {"request": HiringRequest(role="Data Analyst", location="London")},
            config=config,
        )
        assert graph.get_state(config).values["stats"].salary_median is None
    else:  # api_outage
        http = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(503)))
        client = AdzunaClient(
            app_id="id",
            app_key="key",
            mode="live",
            http_client=http,
            circuit_breaker=CircuitBreaker(failure_threshold=20),
            sleep_fn=lambda _: None,
        )
        graph = build_graph(checkpointer=build_checkpointer("memory"), adzuna_client=client)
        res = graph.invoke(
            {"request": HiringRequest(role="Data Analyst", location="London")},
            config=config,
        )

    brief = res.get("brief")
    assert isinstance(brief, MarketBrief)
    assert brief.summary.strip()
    assert brief.run_notes
    assert "The Adzuna API" in brief.attribution
