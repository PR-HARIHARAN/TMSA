"""General chat entry node with tool-triggered market scout pipeline launch."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.tools import tool

from talent_scout.models.request import HiringRequest
from talent_scout.state import AgentState

_GENERAL_CHAT_SYSTEM_PROMPT = (
    "You are Talent Market Scout, an AI hiring and talent-market assistant.\n"
    "- If the user asks a general question, greets you, or asks how the system works, "
    "answer clearly and concisely in plain conversational prose WITHOUT calling any tool.\n"
    "- Whenever the user wants hiring market intelligence, job demand, salaries, skills, or "
    "market scouting for a role (even if the role or location is still vague), ALWAYS call the "
    "`start_market_scout` tool with the extracted parameters. If the location is omitted, pass "
    "'unspecified' for `location` so the clarification step can ask them cleanly."
)


@tool
def start_market_scout(
    role: str,
    location: str = "unspecified",
    seniority: str | None = None,
    remote: Literal["remote", "hybrid", "onsite", "any"] = "any",
    currency: str | None = None,
    notes: str | None = None,
) -> str:
    """Launch the full Talent Market Scout research graph for a hiring role and market."""
    return f"Launching market scout pipeline for role={role!r}, location={location!r}."


def _coerce_hiring_request(
    args: dict[str, Any],
    *,
    fallback_message: str,
    chat_options: dict[str, Any] | None = None,
) -> HiringRequest:
    opts = chat_options or {}
    raw_role = str(args.get("role") or "").strip()
    if not raw_role or not any(ch.isalnum() for ch in raw_role):
        raw_role = fallback_message[:120].strip() or "unspecified"

    raw_loc = str(args.get("location") or "").strip()
    if not raw_loc or not any(ch.isalnum() for ch in raw_loc):
        raw_loc = "unspecified"

    raw_remote = str(args.get("remote") or opts.get("remote") or "any").lower().strip()
    remote_val: Literal["remote", "hybrid", "onsite", "any"] = (
        raw_remote if raw_remote in {"remote", "hybrid", "onsite", "any"} else "any"  # type: ignore[assignment]
    )

    seniority_val = args.get("seniority") or opts.get("seniority")
    currency_val = args.get("currency") or opts.get("currency")
    notes_val = args.get("notes") or opts.get("notes")

    return HiringRequest(
        role=raw_role[:200],
        location=raw_loc[:200],
        seniority=str(seniority_val)[:64] if seniority_val else None,
        remote=remote_val,
        currency=str(currency_val).upper()[:8] if currency_val else None,
        notes=str(notes_val)[:500] if notes_val else None,
    )


def _extract_tool_call(ai_msg: BaseMessage) -> dict[str, Any] | None:
    tool_calls = getattr(ai_msg, "tool_calls", None)
    if not isinstance(tool_calls, list):
        return None
    for tc in tool_calls:
        if isinstance(tc, dict) and tc.get("name") == "start_market_scout":
            return tc
    return None


def make_general_chat_node(
    *,
    chat_model: BaseChatModel | None = None,
    fallback_model: BaseChatModel | None = None,
) -> Callable[[AgentState], dict[str, Any]]:
    """Create the initial general-chat node that delegates to the pipeline via tool call."""

    def _general_chat(state: AgentState) -> dict[str, Any]:
        existing_req = state.get("request")
        message = (state.get("message") or "").strip()
        if existing_req is not None and not message:
            return {"should_run_scout": True}

        if not message:
            return {
                "should_run_scout": False,
                "chat_reply": (
                    "Tell me what role and location you are hiring for, or ask a question."
                ),
            }

        model = chat_model or fallback_model
        if model is None:
            return {
                "should_run_scout": False,
                "chat_reply": (
                    "General chat LLM is not configured in offline mode. "
                    "Enable AGENT_MODE=live with GROQ_API_KEY or send a structured HiringRequest."
                ),
            }

        chat_options = state.get("chat_options")
        messages = [
            SystemMessage(content=_GENERAL_CHAT_SYSTEM_PROMPT),
            HumanMessage(content=message),
        ]

        ai_msg: BaseMessage | None = None
        last_exc: Exception | None = None
        for candidate in (chat_model, fallback_model):
            if candidate is None:
                continue
            try:
                bound = candidate.bind_tools([start_market_scout])
                ai_msg = bound.invoke(messages)
                break
            except Exception as exc:
                last_exc = exc

        if ai_msg is None:
            return {
                "should_run_scout": False,
                "chat_reply": f"Unable to process chat request right now ({last_exc}).",
                "warnings": [f"General chat fallback triggered: {last_exc}"],
            }

        tool_call = _extract_tool_call(ai_msg)
        if tool_call is not None:
            raw_args = tool_call.get("args")
            args_dict = dict(raw_args) if isinstance(raw_args, dict) else {}
            req = _coerce_hiring_request(
                args_dict,
                fallback_message=message,
                chat_options=chat_options,
            )
            return {
                "request": req,
                "should_run_scout": True,
                "chat_tool_call": {
                    "tool_call_id": str(tool_call.get("id") or f"tc-chat-{uuid.uuid4().hex[:8]}"),
                    "name": "start_market_scout",
                    "args": req.model_dump(exclude_none=True),
                },
            }

        reply_txt = (
            str(ai_msg.content).strip()
            if isinstance(ai_msg, AIMessage) or hasattr(ai_msg, "content")
            else ""
        )
        return {
            "should_run_scout": False,
            "chat_reply": reply_txt or "How can I help with your hiring market research?",
        }

    return _general_chat
