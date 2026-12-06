"""Read one support run step by step, to find the step where it went wrong.

    Step 3  model turn 3 (180 tokens) -> issue_refund {"return_id": "RET001", "amount_cents": 2000}
            result success  {"return_id": "RET001", "refunded_cents": 2000, ...}   0.004s

Two sources, both from strands-agents 1.69.0:
  - agent.messages: the model turns, tool calls, tool results, and per-turn token usage
    (assistant message["metadata"]["usage"], set in strands/event_loop/event_loop.py);
  - agent.event_loop_metrics (strands/telemetry/metrics.py EventLoopMetrics): accumulated_usage,
    cycle_count, and traces, a "Cycle N" Trace per model turn whose children include a
    "Tool: <name>" Trace with its duration and metadata["toolUseId"].
Strands also emits OpenTelemetry spans (strands/telemetry/tracer.py): "invoke_agent <name>",
"execute_event_loop_cycle", "chat", and "execute_tool <tool>" with gen_ai.tool.status. AgentCore
Observability reads the same spans in module 11. capture_spans() keeps them in memory, offline.

Run from labs/:
    python -m solution.trace_reader T12                 the trace of ticket T12
    python -m solution.trace_reader T12 --spans         plus its OpenTelemetry spans
"""
from __future__ import annotations

import argparse
import contextlib
import json

STATUS_MARK = {"success": "success", "error": "ERROR", None: "no result"}


def _short(value, limit: int = 110) -> str:
    text = json.dumps(value) if not isinstance(value, str) else value
    return text if len(text) <= limit else text[:limit - 3] + "..."


def tool_durations(agent) -> dict[str, float]:
    """toolUseId -> seconds, from the Trace tree in agent.event_loop_metrics."""
    out = {}
    for cycle in agent.event_loop_metrics.traces:
        for child in cycle.children:
            use_id = child.metadata.get("toolUseId")
            if use_id and child.duration() is not None:
                out[use_id] = child.duration()
    return out


# ---- 06 the numbered trace --------------------------------------------------------------------
def format_trace(agent, title: str = "", mark_step: int | None = None) -> str:
    """A numbered, step-by-step trace of the agent's last conversation.

    One step per tool call and one for the final answer, numbered like the trajectory checks,
    so "diverged at step 3" in the report is "Step 3" here. mark_step adds a >> marker.
    """
    durations = tool_durations(agent)
    lines = [f"Trace: {title}" if title else "Trace"]
    step = turn = 0
    for message in agent.messages:
        role, content = message.get("role"), message.get("content", [])
        if role == "user":
            for block in content:
                if "text" in block:
                    lines.append(f"        customer: {_short(block['text'])}")
                elif "toolResult" in block:
                    res = block["toolResult"]
                    body = next((b["json"] for b in res.get("content", []) if "json" in b),
                                " ".join(b.get("text", "") for b in res.get("content", [])))
                    secs = durations.get(res.get("toolUseId"))
                    timing = f"   {secs:.3f}s" if secs is not None else ""
                    lines.append(f"        result {STATUS_MARK.get(res.get('status'), res.get('status'))}"
                                 f"  {_short(body, 240)}{timing}")
            continue
        turn += 1
        usage = message.get("metadata", {}).get("usage")
        tokens = f"{usage['totalTokens']} tokens" if usage else "no model call"
        uses = [b["toolUse"] for b in content if "toolUse" in b]
        text = " ".join(b["text"] for b in content if "text" in b).strip()
        if uses and text:                    # a model may think aloud before a call: not a step
            lines.append(f"        model turn {turn} says: {_short(text)}")
        actions = [f"{u['name']} {json.dumps(u.get('input', {}))}" for u in uses] or \
                  [f"final answer: {_short(text, 140)}"]
        for what in actions:
            step += 1
            marker = ">>" if step == mark_step else "  "
            lines.append(f"{marker}Step {step}  model turn {turn} ({tokens}) -> {what}")
    usage = agent.event_loop_metrics.accumulated_usage
    lines.append(f"Run: {turn} model turns, {agent.event_loop_metrics.cycle_count} event-loop cycles, "
                 f"tokens in={usage['inputTokens']} out={usage['outputTokens']} total={usage['totalTokens']}")
    return "\n".join(lines)


# ---- OpenTelemetry spans, kept in memory ------------------------------------------------------
_EXPORTER = None


@contextlib.contextmanager
def capture_spans():
    """Collect the OpenTelemetry spans Strands emits while the block runs; nothing leaves the process.

    OpenTelemetry allows one global TracerProvider per process, so the first call installs an
    SDK provider with an in-memory exporter (unless one is already set) and later calls reuse it.
    """
    global _EXPORTER
    from opentelemetry import trace as trace_api
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    if _EXPORTER is None:
        provider = trace_api.get_tracer_provider()
        if not isinstance(provider, TracerProvider):
            provider = TracerProvider()
            trace_api.set_tracer_provider(provider)
        _EXPORTER = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(_EXPORTER))
    _EXPORTER.clear()
    spans: list = []
    try:
        yield spans
    finally:
        spans.extend(sorted(_EXPORTER.get_finished_spans(), key=lambda s: s.start_time))
        _EXPORTER.clear()


def format_spans(spans) -> str:
    lines = ["OpenTelemetry spans (start order):"]
    for span in spans:
        attrs = span.attributes or {}
        extra = []
        if "gen_ai.tool.status" in attrs:
            extra.append(f"status={attrs['gen_ai.tool.status']}")
        if "gen_ai.usage.total_tokens" in attrs:
            extra.append(f"total_tokens={attrs['gen_ai.usage.total_tokens']}")
        lines.append(f"  {span.name}  {' '.join(extra)}".rstrip())
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    from .run_eval import DEFAULT_TICKETS, evaluate_ticket, load_tickets, run_ticket

    parser = argparse.ArgumentParser(description="Print the numbered trace of one evaluation ticket.")
    parser.add_argument("ticket_id")
    parser.add_argument("--tickets", default=str(DEFAULT_TICKETS))
    parser.add_argument("--spans", action="store_true", help="also print the OpenTelemetry spans")
    args = parser.parse_args(argv)

    tickets = {t["id"]: t for t in load_tickets(args.tickets)}
    if args.ticket_id not in tickets:
        parser.error(f"no ticket {args.ticket_id!r}; choose one of {', '.join(tickets)}")
    ticket = tickets[args.ticket_id]
    with capture_spans() if args.spans else contextlib.nullcontext([]) as spans:
        record = run_ticket(ticket)
    report = evaluate_ticket(ticket, record, use_judge=False)
    print(format_trace(record.agent, f"{ticket['id']} {ticket['title']}", report["diverged_at_step"]))
    for check in report["checks"]:
        if not check["passed"]:
            print(f"FAILED {check['name']} at step {check['step']}: {check['detail']}")
    if args.spans:
        print(format_spans(spans))


if __name__ == "__main__":
    main()
