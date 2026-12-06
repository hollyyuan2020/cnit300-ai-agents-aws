"""For comparison: the limits Strands 1.69.0 ships, next to the hooks you built.

Built in (strands/types/agent.py `Limits`, strands/agent/agent.py `__call__` and `cancel`):

  agent(prompt, limits={"turns": 6, "total_tokens": 2000})
      Stops at the next turn boundary. result.stop_reason is "limit_turns",
      "limit_total_tokens", or "limit_output_tokens". No exception is raised.
  agent(prompt, cancel_signal=event)   with a threading.Event the caller owns
      Setting the event (from a timer, a disconnect handler, ...) cancels the run.
      result.stop_reason is "cancelled".
  agent.cancel()
      The same, triggered on the agent itself; thread-safe. On an idle agent it cancels the
      next invocation.

The hook-based stops in stopping.py end with result.stop_reason == "end_turn", the same as a
normal answer, which is why they record their reason in agent.state. Built-in limits report a
distinct stop_reason. In production, prefer the built-ins for turns, tokens, and timeouts, and
use hooks for policy Strands does not ship, such as the circuit breaker.

Run from labs/:   python -m solution.builtin_limits
"""
from __future__ import annotations

import threading

from strands.agent import AgentResult


def ask_with_limits(agent, prompt: str, turns: int = 6, total_tokens: int = 2000) -> AgentResult:
    """Built-in per-invocation limits instead of MaxIterations and TokenBudget."""
    return agent(prompt, limits={"turns": turns, "total_tokens": total_tokens})


def ask_with_deadline(agent, prompt: str, seconds: float,
                      cancel_signal: threading.Event | None = None) -> AgentResult:
    """Built-in cancellation instead of Timeout: a timer sets a caller-owned event."""
    signal = cancel_signal or threading.Event()
    timer = threading.Timer(seconds, signal.set)
    timer.daemon = True
    timer.start()
    try:
        return agent(prompt, cancel_signal=signal)
    finally:
        timer.cancel()


def demo() -> None:
    from sim_model import ScriptedModel, loop_forever

    from .support_agent import build_support_agent

    model = ScriptedModel(loop_forever("check_inventory", {"sku": "CAP"}, 50))
    agent = build_support_agent(model, stop_conditions=[])          # no hooks: built-ins only
    result = ask_with_limits(agent, "Is the Stout Cap back in stock yet? Keep checking!", turns=3)
    print(f"limits={{'turns': 3}}   stop_reason={result.stop_reason}   model calls={model.calls}")

    already_set = threading.Event()
    already_set.set()                                               # as if the deadline passed
    result = ask_with_deadline(agent, "Any news?", seconds=30.0, cancel_signal=already_set)
    print(f"cancel_signal set    stop_reason={result.stop_reason}")

    agent.cancel()                                                  # idle agent: cancels the next run
    result = agent("And now?")
    print(f"agent.cancel()       stop_reason={result.stop_reason}")


if __name__ == "__main__":
    demo()
