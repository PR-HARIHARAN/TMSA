"""Terminal chat-style SSE client for live runs and offline SimulatedRuntime demos."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from typing import Any

import httpx

from talent_scout.api.event_bus import EventEmitter, InProcessEventBus
from talent_scout.api.events import (
    BatchProgressData,
    BriefReadyData,
    InterruptRequestedData,
    MessageCompletedData,
    MessageDeltaData,
    RunCompletedData,
    StatusTextData,
    StepCompletedData,
    StepStartedData,
    StreamEvent,
    ToolCallCompletedData,
    ToolCallProgressData,
    ToolCallStartedData,
    UsageData,
    WarningData,
)
from talent_scout.api.runtime import SimulatedRuntime
from talent_scout.models.request import HiringRequest


def render_event(ev: StreamEvent, *, out: Any = sys.stdout) -> None:
    """Render a single StreamEvent as a chat-like terminal display."""
    d = ev.data
    if isinstance(d, StepStartedData):
        out.write(f"\n[Step {d.index}] {d.label}...\n")
    elif isinstance(d, StepCompletedData):
        dur = f" ({d.duration_ms:.0f}ms)" if d.duration_ms is not None else ""
        summ = f" — {d.summary}" if d.summary else ""
        out.write(f"  ✓ {d.label}{summ}{dur}\n")
    elif isinstance(d, StatusTextData):
        out.write(f"  · {d.text}\n")
    elif isinstance(d, ToolCallStartedData):
        out.write(f"  [Tool] {d.label} args={json.dumps(d.args)}\n")
    elif isinstance(d, ToolCallProgressData):
        out.write(f"    ↳ {d.kind}: {json.dumps(d.detail)}\n")
    elif isinstance(d, ToolCallCompletedData):
        out.write(
            f"  [Tool Done] attempts={d.attempts} ({d.duration_ms:.0f}ms) "
            f"summary={json.dumps(d.result_summary)}\n"
        )
    elif isinstance(d, BatchProgressData):
        bar = "#" * d.done + "-" * max(0, d.total - d.done)
        out.write(f"  [Batches] [{bar}] {d.done}/{d.total} (failed={d.failed})\n")
    elif isinstance(d, WarningData):
        out.write(f"  [Warning:{d.code}] {d.message}\n")
    elif ev.type == "message.started":
        out.write("\nAssistant: ")
    elif isinstance(d, MessageDeltaData):
        out.write(d.delta)
        out.flush()
    elif isinstance(d, MessageCompletedData):
        out.write("\n")
    elif isinstance(d, InterruptRequestedData):
        out.write(f"\n[Input Needed ({d.kind})]\n")
        for idx, q in enumerate(d.questions, start=1):
            out.write(f"  Q{idx}: {q}\n")
    elif isinstance(d, BriefReadyData):
        out.write(f"\n[Brief Ready] {d.brief_url}\n")
    elif isinstance(d, UsageData):
        out.write(
            f"[Usage] tokens_in={d.tokens_in} tokens_out={d.tokens_out} api_calls={d.api_calls}\n"
        )
    elif isinstance(d, RunCompletedData):
        out.write(f"[Run {d.status}] ({d.duration_ms:.0f}ms)\n")


async def run_demo(role: str, location: str) -> None:
    """Run an offline SimulatedRuntime session and render its streamed events."""
    run_id = str(uuid.uuid4())
    bus = InProcessEventBus()
    emitter = EventEmitter(run_id=run_id, bus=bus)
    runtime = SimulatedRuntime(step_delay_s=0.01, simulate_batch_failure=True)
    req = HiringRequest(role=role, location=location)

    queue = bus.subscribe(run_id)
    try:

        async def _consume() -> None:
            while True:
                ev = await queue.get()
                render_event(ev)
                if ev.type == "run.completed" or (
                    ev.type == "run.status" and ev.data.status == "awaiting_input"
                ):
                    break

        consumer = asyncio.create_task(_consume())
        async for signal in runtime.stream(
            run_id=run_id, user_input=req, resume=None, emitter=emitter
        ):
            if signal.kind == "interrupt":
                await consumer
                print("\n  [Simulated User Reply]: Backend Software Engineer | Austin, TX")
                consumer = asyncio.create_task(_consume())
                async for _ in runtime.stream(
                    run_id=run_id,
                    user_input=req,
                    resume={
                        "interrupt_id": signal.interrupt_id,
                        "role": "Backend Software Engineer",
                        "location": "Austin, TX",
                    },
                    emitter=emitter,
                ):
                    pass
        await consumer
    finally:
        bus.unsubscribe(run_id, queue)


async def stream_http(base_url: str, run_id: str, token: str, after_seq: int = 0) -> None:
    """Connect to an HTTP SSE /api/runs/{run_id}/stream endpoint and print events."""
    from talent_scout.api.events import STREAM_EVENT_ADAPTER

    headers = {"Authorization": f"Bearer {token}"}
    if after_seq > 0:
        headers["Last-Event-ID"] = str(after_seq)
    url = f"{base_url.rstrip('/')}/api/runs/{run_id}/stream"
    async with (
        httpx.AsyncClient(timeout=None) as client,
        client.stream("GET", url, headers=headers) as resp,
    ):
        resp.raise_for_status()
        async for line in resp.aiter_lines():
            if line.startswith("data: "):
                payload = json.loads(line[6:])
                ev = STREAM_EVENT_ADAPTER.validate_python(payload)
                render_event(ev)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Talent Market Scout SSE terminal client")
    parser.add_argument("--demo", action="store_true", help="Run offline SimulatedRuntime demo")
    parser.add_argument("--role", default="Engineer", help="Target role for --demo")
    parser.add_argument("--location", default="Texas", help="Target location for --demo")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--run-id", default="")
    parser.add_argument("--token", default="")
    parser.add_argument("--after-seq", type=int, default=0)
    args = parser.parse_args(argv)

    if args.demo or not args.run_id:
        asyncio.run(run_demo(args.role, args.location))
    else:
        asyncio.run(stream_http(args.base_url, args.run_id, args.token, args.after_seq))


if __name__ == "__main__":
    main()
