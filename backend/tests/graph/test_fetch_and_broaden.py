"""Graph tests for P3 tool-bound fetching, 200+ pagination, broaden loop, and plan approval."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.types import Command

from talent_scout.graph import build_graph
from talent_scout.graph.nodes.plan import infer_country
from talent_scout.llm.prompts.plan import SearchPlanDraft
from talent_scout.models.request import HiringRequest
from talent_scout.persistence import build_checkpointer
from talent_scout.state import AgentInput
from talent_scout.tools.adzuna import AdzunaClient
from talent_scout.tools.replay import ReplayStore, normalize_query_key


class _FakeToolCallingModel(BaseChatModel):
    """Offline fake chat model supporting bind_tools() for graph tests."""

    tool_script: list[list[dict[str, Any]]]
    _step: int = 0

    @property
    def _llm_type(self) -> str:
        return "fake-tool-calling"

    def bind_tools(
        self,
        tools: Sequence[Any],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, AIMessage]:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self._step < len(self.tool_script):
            calls = self.tool_script[self._step]
            self._step += 1
            msg = AIMessage(content="", tool_calls=calls)
        else:
            msg = AIMessage(content="Fetching complete.")
        return ChatResult(generations=[ChatGeneration(message=msg)])


def _make_page_payload(page: int, count: int = 225, page_size: int = 50) -> dict[str, Any]:
    start = (page - 1) * page_size
    end = min(start + page_size, count)
    results = [
        {
            "id": f"job-{idx}",
            "title": f"Data Analyst #{idx}",
            "company": {"display_name": f"Company {idx % 10}"},
            "location": {"display_name": "Bangalore"},
            "description": f"Analyze data with SQL and Python #{idx}",
            "salary_min": 1200000,
            "salary_max": 1800000,
            "salary_is_predicted": "0",
            "created": "2026-12-01T00:00:00Z",
            "redirect_url": f"https://www.adzuna.in/jobs/{idx}",
        }
        for idx in range(start, end)
    ]
    return {"count": count, "results": results}


def test_pagination_fetches_over_200_postings_via_bound_tool(tmp_path: Path) -> None:
    store = ReplayStore(fixtures_dir=tmp_path)
    for page in range(1, 6):
        key = normalize_query_key(
            country="in",
            what="Data Analyst",
            where="Bangalore",
            page=page,
            max_days_old=30,
            results_per_page=50,
        )
        store.register(key, _make_page_payload(page, count=225, page_size=50))

    client = AdzunaClient(mode="replay", replay_store=store)
    script = [
        [
            {
                "name": "search_jobs",
                "args": {
                    "what": "Data Analyst",
                    "where": "Bangalore",
                    "country": "in",
                    "page": page,
                    "max_days_old": 30,
                    "results_per_page": 50,
                },
                "id": f"tc-{page}",
                "type": "tool_call",
            }
            for page in range(1, 6)
        ]
    ]
    fake_model = _FakeToolCallingModel(tool_script=script)

    checkpointer = build_checkpointer("memory")
    graph = build_graph(
        checkpointer=checkpointer,
        adzuna_client=client,
        fetch_model=fake_model,
    )
    config: RunnableConfig = {"configurable": {"thread_id": "pag-200"}}
    initial: AgentInput = {"request": HiringRequest(role="Data Analyst", location="Bangalore")}

    result = graph.invoke(initial, config=config)
    snapshot = graph.get_state(config)

    assert result["brief"] is not None
    assert len(snapshot.values["postings"]) == 225
    assert snapshot.values["insufficient"] is False
    assert snapshot.values["retries_used"] == 0


def test_niche_query_broadens_exactly_twice_then_proceeds_insufficient(tmp_path: Path) -> None:
    store = ReplayStore(fixtures_dir=tmp_path)
    client = AdzunaClient(mode="replay", replay_store=store)

    checkpointer = build_checkpointer("memory")
    graph = build_graph(
        checkpointer=checkpointer,
        adzuna_client=client,
        min_relevant=15,
    )
    config: RunnableConfig = {"configurable": {"thread_id": "niche-1"}}
    initial: AgentInput = {
        "request": HiringRequest(
            role="Senior Quantum Rust Compiler Architect", location="Austin, TX"
        )
    }

    result = graph.invoke(initial, config=config)
    snapshot = graph.get_state(config)

    assert result["brief"] is not None
    assert snapshot.values["retries_used"] == 2
    assert snapshot.values["insufficient"] is True
    assert any("Broaden step 1" in a for a in snapshot.values["assumptions"])
    assert any("Broaden step 2" in a for a in snapshot.values["assumptions"])
    assert any("thin data" in w.lower() for w in result["warnings"])


def test_optional_approve_plan_pause_and_edit(tmp_path: Path) -> None:
    store = ReplayStore(fixtures_dir=tmp_path)
    client = AdzunaClient(mode="replay", replay_store=store)
    checkpointer = build_checkpointer("memory")
    graph = build_graph(
        checkpointer=checkpointer,
        adzuna_client=client,
        approve_plan_enabled=True,
        min_relevant=0,
    )
    config: RunnableConfig = {"configurable": {"thread_id": "approve-1"}}
    initial: AgentInput = {"request": HiringRequest(role="Data Analyst", location="London")}

    paused = graph.invoke(initial, config=config)
    assert "__interrupt__" in paused
    assert "plan" in paused["__interrupt__"][0].value

    resumed = graph.invoke(
        Command(resume={"approved": True, "max_days_old": 14}),
        config=config,
    )
    snapshot = graph.get_state(config)
    assert "__interrupt__" not in resumed
    assert snapshot.values["plan"].max_days_old == 14


class _FakePlanModel(BaseChatModel):
    fail: bool = False

    @property
    def _llm_type(self) -> str:
        return "fake-plan"

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        parent = self

        class _Runner(Runnable[Any, Any]):
            def invoke(self, input: Any, config: Any = None, **kw: Any) -> Any:
                if parent.fail:
                    raise RuntimeError("Plan LLM error")
                return SearchPlanDraft(
                    title_variants=["ML Engineer", "Machine Learning Engineer"],
                    secondary_variants=["AI Engineer"],
                    broad_variants=["Data Scientist"],
                    country="de",
                    normalized_location="Berlin",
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


def test_plan_search_llm_resolves_country_and_promotes_tiered_variants(tmp_path: Path) -> None:
    store = ReplayStore(fixtures_dir=tmp_path)
    client = AdzunaClient(mode="replay", replay_store=store)
    graph = build_graph(
        checkpointer=build_checkpointer("memory"),
        adzuna_client=client,
        plan_model=_FakePlanModel(),
        min_relevant=15,
    )
    config: RunnableConfig = {"configurable": {"thread_id": "plan-llm-1"}}
    initial: AgentInput = {"request": HiringRequest(role="ML Engineer", location="Berlin")}

    graph.invoke(initial, config=config)
    plan = graph.get_state(config).values["plan"]
    assert plan.country == "de"
    assert "Machine Learning Engineer" in plan.title_variants
    # Broaden Step 1 promoted secondary & broad tiers
    assert "AI Engineer" in plan.title_variants
    assert "Data Scientist" in plan.title_variants


def test_infer_country_uses_currency_fallback_for_unknown_city() -> None:
    assert infer_country("Some Small Village", currency="INR") == "in"
    assert infer_country("Some Small Town", currency="USD") == "us"
    assert infer_country("Pune") == "in"


def test_approve_plan_supports_role_experience_and_chat_instruction_edits(tmp_path: Path) -> None:
    store = ReplayStore(fixtures_dir=tmp_path)
    client = AdzunaClient(mode="replay", replay_store=store)
    graph = build_graph(
        checkpointer=build_checkpointer("memory"),
        adzuna_client=client,
        approve_plan_enabled=True,
        min_relevant=0,
    )
    config: RunnableConfig = {"configurable": {"thread_id": "approve-edit-chat"}}
    paused = graph.invoke(
        {"request": HiringRequest(role="Data Analyst", location="London")},
        config=config,
    )
    assert "__interrupt__" in paused
    plan_payload = paused["__interrupt__"][0].value["plan"]
    assert plan_payload["role"] == "Data Analyst"
    assert plan_payload["location"] == "London"

    resumed = graph.invoke(
        Command(
            resume={
                "approved": True,
                "instructions": (
                    "change role to Backend Python Engineer, 5+ years, city to Pune, 14 days"
                ),
            }
        ),
        config=config,
    )
    assert "__interrupt__" not in resumed
    snap = graph.get_state(config)
    assert snap.values["plan"].role == "Backend Python Engineer"
    assert snap.values["plan"].title_variants[0] == "Backend Python Engineer"
    assert "5+ years" in (snap.values["plan"].seniority or "")
    assert snap.values["plan"].location == "Pune"
    assert snap.values["plan"].country == "in"
    assert snap.values["plan"].max_days_old == 14
