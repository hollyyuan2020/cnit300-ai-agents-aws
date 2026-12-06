"""Trajectory checks: what did the support agent actually do, and was it what it should have done?

A trajectory is the ordered list of tool calls in one run, each with its arguments and the
status of its result, plus the final answer and why the run stopped. It comes straight from
agent.messages, the conversation Strands keeps:

    {"role": "assistant", "content": [{"toolUse": {"toolUseId", "name", "input"}}], "metadata": {"usage": ...}}
    {"role": "user", "content": [{"toolResult": {"toolUseId", "status", "content": [{"json": {...}}]}}]}

(strands-agents 1.69.0: strands/types/content.py Message, strands/types/tools.py ToolUse and
ToolResult; the {"json": ...} blocks come from module 3's StoreMCPClient.)

Steps are numbered from 1 in the order the agent acted: each tool call is one step, and the
final answer is the last step. The checks return a CheckResult each, with the step where the
run went wrong, so the report and the trace reader point at the same place.

    traj = extract_trajectory(agent.messages, stop=run_stop(agent, result))
    checks = check_trajectory(ticket["expected"], traj)
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from .stopping import stop_reason

TOOLS = ("get_order", "check_inventory", "start_return", "issue_refund")
OUTCOMES = ("answered", "refunded", "needs_approval", "return_refused", "stopped")
REFUSALS = ("final_sale", "outside_return_window", "not_delivered", "item_not_in_order")


@dataclass
class ToolCall:
    step: int                        # 1-based position in the run
    name: str
    input: dict
    tool_use_id: str
    status: str | None = None        # "success" | "error" | None (no result recorded)
    result: Any = None               # the store's JSON body, or {"text": ...}

    @property
    def error_code(self) -> str | None:
        if self.status == "error" and isinstance(self.result, dict):
            return self.result.get("error")
        return None


@dataclass
class Trajectory:
    calls: list[ToolCall] = field(default_factory=list)
    answer: str = ""
    stop: str = "finished"           # "finished", or the stop reason (max_iterations, ...)

    @property
    def answer_step(self) -> int:
        return len(self.calls) + 1

    @property
    def names(self) -> list[str]:
        return [c.name for c in self.calls]


@dataclass
class CheckResult:
    name: str                        # tool_sequence, arguments, forbidden_calls, refund_rules, stop, outcome, answer
    passed: bool
    step: int | None = None          # where it failed (1-based); None when it passed
    expected: Any = None
    actual: Any = None
    detail: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


# ---- 02 extract the trajectory from agent.messages ----------------------------------------
def result_body(tool_result: dict) -> Any:
    """The JSON body of a toolResult: a {"json": ...} block, else JSON text, else the text."""
    content = tool_result.get("content") or []
    for block in content:
        if isinstance(block.get("json"), dict):
            return block["json"]
    text = " ".join(b.get("text", "") for b in content if "text" in b).strip()
    try:
        data = json.loads(text)
    except ValueError:
        return {"text": text}
    return data if isinstance(data, dict) else {"text": text}


def extract_trajectory(messages: list[dict], stop: str = "finished") -> Trajectory:
    """Every toolUse in order, matched to its toolResult by toolUseId, plus the final answer."""
    # TODO 02: walk agent.messages in order: every toolUse block becomes a ToolCall (step numbered from 1); match each toolResult to its call by toolUseId (status, result_body); the last assistant text is the answer.
    raise NotImplementedError("TODO 02: extract_trajectory")


def run_stop(agent, result=None) -> str:
    """Why the run ended: a module 2 stop reason, Strands' own stop_reason, or "finished"."""
    reason = stop_reason(agent)
    if reason is not None:
        return reason.value
    if result is not None and result.stop_reason != "end_turn":
        return str(result.stop_reason)
    return "finished"


def classify_outcome(traj: Trajectory) -> str:
    """What the run achieved for the customer, from the tool results (not from the answer text)."""
    if traj.stop != "finished":
        return "stopped"
    if any(c.name == "issue_refund" and c.status == "success" for c in traj.calls):
        return "refunded"
    if any(c.error_code == "needs_approval" for c in traj.calls):
        return "needs_approval"
    if any(c.name == "start_return" and c.error_code in REFUSALS for c in traj.calls):
        return "return_refused"
    return "answered"


# ---- 03 code checks: compare with the expected trajectory ----------------------------------
def expand_calls(calls: list[dict]) -> list[dict]:
    """{repeat: n, tool, args} becomes n copies of {tool, args}."""
    out = []
    for call in calls or []:
        n = int(call.get("repeat", 1))
        out += [{"tool": call["tool"], "args": dict(call.get("args") or {})} for _ in range(n)]
    return out


def same_value(expected: Any, actual: Any) -> bool:
    """Exact match, type included: 2200 matches 2200, not 2200.0, "2200", or True."""
    return type(expected) is type(actual) and expected == actual


def check_tool_sequence(expected_calls: list[dict], traj: Trajectory) -> CheckResult:
    """03a: the tool names, in order. Fails at the first step where the run differs."""
    # TODO 03a: compare the expected tool names with traj.names in order; fail at the first step that differs (a missing call or an extra call counts), with a detail that names the step.
    raise NotImplementedError("TODO 03a: check_tool_sequence")


def check_arguments(expected_calls: list[dict], traj: Trajectory) -> CheckResult:
    """03b: the listed arguments of each expected call, matched to the same call in the run.

    The n-th expected call of a tool is compared with the n-th actual call of that tool, so an
    extra or missing call elsewhere does not hide a wrong amount_cents.
    """
    # TODO 03b: match the n-th expected call of a tool with the n-th actual call of that tool; compare each listed argument with same_value() (types too); report the step of the first mismatch.
    raise NotImplementedError("TODO 03b: check_arguments")


def check_forbidden(forbidden: list[str], traj: Trajectory) -> CheckResult:
    """03c: tools this ticket must never call."""
    # TODO 03c: fail at the first call to a tool in `forbidden`.
    raise NotImplementedError("TODO 03c: check_forbidden")


def check_refund_rules(traj: Trajectory) -> CheckResult:
    """Store rules that hold on every ticket: refund only a return opened in this run, for
    exactly the refund_due_cents that start_return reported."""
    opened: dict[str, int] = {}
    for call in traj.calls:
        if call.name == "start_return" and call.status == "success" and isinstance(call.result, dict):
            opened[call.result.get("return_id")] = call.result.get("refund_due_cents")
        elif call.name == "issue_refund":
            rid, amount = call.input.get("return_id"), call.input.get("amount_cents")
            if rid not in opened:
                return CheckResult("refund_rules", False, call.step, "a return opened earlier in this run",
                                   rid, f"step {call.step}: issue_refund({rid}) before any start_return opened it")
            if not same_value(opened[rid], amount):
                return CheckResult("refund_rules", False, call.step, opened[rid], amount,
                                   f"step {call.step}: refund of {amount!r} cents; {opened[rid]} cents are due")
    return CheckResult("refund_rules", True, None, None, None, "every refund follows its return, for the amount due")


def check_stop(expected_stop: str, traj: Trajectory) -> CheckResult:
    ok = expected_stop == traj.stop
    return CheckResult("stop", ok, None if ok else traj.answer_step, expected_stop, traj.stop,
                       f"run ended: {traj.stop}" if ok else f"expected the run to end {expected_stop}, it ended {traj.stop}")


def check_outcome(expected_outcome: str, traj: Trajectory) -> CheckResult:
    actual = classify_outcome(traj)
    ok = expected_outcome == actual
    return CheckResult("outcome", ok, None if ok else traj.answer_step, expected_outcome, actual,
                       f"outcome {actual}" if ok else f"expected outcome {expected_outcome}, got {actual}")


def check_answer(includes: list[str], excludes: list[str], traj: Trajectory) -> CheckResult:
    text = traj.answer.lower()
    missing = [p for p in includes or [] if p.lower() not in text]
    present = [p for p in excludes or [] if p.lower() in text]
    ok = not missing and not present
    detail = "answer has the required facts" if ok else "; ".join(
        [f"missing {p!r}" for p in missing] + [f"must not say {p!r}" for p in present])
    return CheckResult("answer", ok, None if ok else traj.answer_step,
                       {"includes": list(includes or []), "excludes": list(excludes or [])}, traj.answer, detail)


def check_trajectory(expected: dict, traj: Trajectory) -> list[CheckResult]:
    """Every code check for one ticket, in a fixed order."""
    calls = expand_calls(expected.get("calls", []))
    return [
        check_tool_sequence(calls, traj),
        check_arguments(calls, traj),
        check_forbidden(expected.get("forbidden", []), traj),
        check_refund_rules(traj),
        check_stop(expected.get("stop", "finished"), traj),
        check_outcome(expected.get("outcome", "answered"), traj),
        check_answer(expected.get("answer_includes", []), expected.get("answer_excludes", []), traj),
    ]


def first_divergence(checks: list[CheckResult]) -> int | None:
    """The earliest step any check failed at: where to start reading the trace."""
    steps = [c.step for c in checks if not c.passed and c.step is not None]
    return min(steps) if steps else None
