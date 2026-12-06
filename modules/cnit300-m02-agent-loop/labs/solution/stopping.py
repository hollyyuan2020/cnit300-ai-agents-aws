"""Stopping conditions for the support agent, built as Strands hooks.

A runaway agent keeps calling the model (and spending tokens) until something stops it.
Each class below is a Strands HookProvider that watches one thing and ends the run with its
own StopReason:

    MaxIterations   model calls per run          -> StopReason.MAX_ITERATIONS
    TokenBudget     tokens the model reports     -> StopReason.TOKEN_BUDGET
    Timeout         wall-clock seconds per run   -> StopReason.TIMEOUT
    CircuitBreaker  N tool failures in a row     -> StopReason.CIRCUIT_OPEN

How a stop works (strands-agents 1.69.0, strands/hooks/events.py and
strands/event_loop/event_loop.py):
  - BeforeModelCallEvent.cancel = "<text>" skips the model call and ends the turn with
    <text> as the assistant's answer.
  - AfterToolsEvent.end_turn = "<text>" ends the turn after the tools ran, without calling
    the model again.
Either way agent(...) returns normally, the reason is logged, and the caller reads it with
stop_reason(agent).
"""
from __future__ import annotations

import logging
import time
from enum import Enum
from typing import Callable

from strands.hooks import (
    AfterModelCallEvent,
    AfterToolCallEvent,
    AfterToolsEvent,
    BeforeInvocationEvent,
    BeforeModelCallEvent,
    HookProvider,
    HookRegistry,
)

logger = logging.getLogger("stout.support_agent.stopping")

STATE_KEY = "stop_reason"  # where the reason lives in agent.state


class StopReason(str, Enum):
    MAX_ITERATIONS = "max_iterations"
    TOKEN_BUDGET = "token_budget"
    TIMEOUT = "timeout"
    CIRCUIT_OPEN = "circuit_open"


def stop_reason(agent) -> StopReason | None:
    """Why the agent's last run was stopped, or None if it finished on its own."""
    value = agent.state.get(STATE_KEY)
    return StopReason(value) if value else None


def _record_stop(agent, reason: StopReason, detail: str) -> str:
    """Log the stop, save it in agent.state, and return the text the customer sees."""
    logger.warning("stop_reason=%s | %s", reason.value, detail)
    agent.state.set(STATE_KEY, reason.value)
    return f"[stopped: {reason.value}] {detail} A Stout Store teammate will follow up."


class StopCondition(HookProvider):
    """Base class: every condition resets at the start of each run (each agent(...) call)."""

    def register_hooks(self, registry: HookRegistry, **kwargs) -> None:
        registry.add_callback(BeforeInvocationEvent, self._start_run)

    def _start_run(self, event: BeforeInvocationEvent) -> None:
        event.agent.state.set(STATE_KEY, None)
        self.reset()

    def reset(self) -> None:
        """Clear per-run counters. Subclasses override."""


class MaxIterations(StopCondition):
    """Allow at most `max_calls` model calls per run."""

    def __init__(self, max_calls: int = 6):
        self.max_calls = max_calls
        self.calls = 0

    def register_hooks(self, registry: HookRegistry, **kwargs) -> None:
        super().register_hooks(registry)
        registry.add_callback(BeforeModelCallEvent, self.before_model_call)

    def reset(self) -> None:
        self.calls = 0

    def before_model_call(self, event: BeforeModelCallEvent) -> None:
        if event.cancel:                         # another condition already stopped the run
            return
        if self.calls >= self.max_calls:
            event.cancel = _record_stop(event.agent, StopReason.MAX_ITERATIONS,
                                        f"Reached {self.max_calls} model calls.")
            return
        self.calls += 1


class TokenBudget(StopCondition):
    """Stop before the next model call once the run has used `max_tokens` tokens.

    Usage comes from what the model reports on each response. The check runs before each
    call, so a run can go over the budget by at most one model call.
    """

    def __init__(self, max_tokens: int = 2000):
        self.max_tokens = max_tokens
        self.used = 0

    def register_hooks(self, registry: HookRegistry, **kwargs) -> None:
        super().register_hooks(registry)
        registry.add_callback(AfterModelCallEvent, self.after_model_call)
        registry.add_callback(BeforeModelCallEvent, self.before_model_call)

    def reset(self) -> None:
        self.used = 0

    def after_model_call(self, event: AfterModelCallEvent) -> None:
        if event.stop_response is None:          # the model call failed: nothing to count
            return
        usage = event.stop_response.message.get("metadata", {}).get("usage", {})
        self.used += usage.get("totalTokens", 0)

    def before_model_call(self, event: BeforeModelCallEvent) -> None:
        if not event.cancel and self.used >= self.max_tokens:
            event.cancel = _record_stop(event.agent, StopReason.TOKEN_BUDGET,
                                        f"Used {self.used} of {self.max_tokens} tokens.")


class Timeout(StopCondition):
    """Stop before the next model call once the run has lasted `seconds`.

    `clock` is injectable so tests can use a fake clock instead of sleeping.
    """

    def __init__(self, seconds: float = 30.0, clock: Callable[[], float] = time.monotonic):
        self.seconds, self.clock = seconds, clock
        self.started = 0.0

    def register_hooks(self, registry: HookRegistry, **kwargs) -> None:
        super().register_hooks(registry)
        registry.add_callback(BeforeModelCallEvent, self.before_model_call)

    def reset(self) -> None:
        self.started = self.clock()

    def before_model_call(self, event: BeforeModelCallEvent) -> None:
        elapsed = self.clock() - self.started
        if not event.cancel and elapsed >= self.seconds:
            event.cancel = _record_stop(event.agent, StopReason.TIMEOUT,
                                        f"Ran {elapsed:.1f}s; the limit is {self.seconds:.1f}s.")


class CircuitBreaker(StopCondition):
    """Open after `max_failures` tool failures in a row; a successful tool call resets the count."""

    def __init__(self, max_failures: int = 3):
        self.max_failures = max_failures
        self.failures = 0

    def register_hooks(self, registry: HookRegistry, **kwargs) -> None:
        super().register_hooks(registry)
        registry.add_callback(AfterToolCallEvent, self.after_tool_call)
        registry.add_callback(AfterToolsEvent, self.after_tools)

    def reset(self) -> None:
        self.failures = 0

    def after_tool_call(self, event: AfterToolCallEvent) -> None:
        if event.result.get("status") == "error":
            self.failures += 1
            logger.info("tool=%s failed (%d in a row)", event.tool_use["name"], self.failures)
        else:
            self.failures = 0

    def after_tools(self, event: AfterToolsEvent) -> None:
        if not event.end_turn and self.failures >= self.max_failures:
            event.end_turn = _record_stop(event.agent, StopReason.CIRCUIT_OPEN,
                                          f"{self.failures} store calls failed in a row.")


def default_stopping_conditions() -> list[StopCondition]:
    """Sensible limits for one support question during the Black Friday rush."""
    return [MaxIterations(6), TokenBudget(2000), Timeout(30.0), CircuitBreaker(3)]
