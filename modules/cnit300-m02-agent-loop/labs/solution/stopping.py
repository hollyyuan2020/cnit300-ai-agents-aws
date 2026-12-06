"""Stopping conditions for the support agent, built as Strands hooks.

A runaway agent keeps calling the model (and spending tokens) until something stops it.
Each class below is a Strands HookProvider that watches one thing and ends the run with its
own StopReason:

    MaxIterations   completed model responses per run   -> StopReason.MAX_ITERATIONS
    TokenBudget     tokens the model reports per run    -> StopReason.TOKEN_BUDGET
    Timeout         wall-clock seconds per run          -> StopReason.TIMEOUT
    CircuitBreaker  the store API keeps failing         -> StopReason.CIRCUIT_OPEN
                    (state is kept across runs: closed -> open -> half-open)

How a stop works (strands-agents 1.69.0, strands/hooks/events.py and
strands/event_loop/event_loop.py):
  - BeforeModelCallEvent.cancel = "<text>" skips the model call and ends the turn with
    <text> as the assistant's answer.
  - AfterToolsEvent.end_turn = "<text>" ends the turn after the tools ran, without calling
    the model again.
  - BeforeToolCallEvent.cancel_tool = "<text>" skips one tool call; the model sees <text>
    as an error result.
Either way agent(...) returns normally. The customer sees a neutral message (STOP_MESSAGE);
the reason and the detail go to the log and to agent.state, where stop_reason(agent) reads it.

Strands 1.69.0 also has built-in limits for turns, tokens, and cancellation; see
builtin_limits.py. This lab builds them as hooks to teach the hook lifecycle.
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
    BeforeToolCallEvent,
    HookProvider,
    HookRegistry,
)

logger = logging.getLogger("stout.support_agent.stopping")

STATE_KEY = "stop_reason"     # where the reason lives in agent.state
DETAIL_KEY = "stop_detail"    # the operator-facing detail (never shown to the customer)

# What the customer sees when a run is stopped. It says nothing about internal limits, and it
# becomes part of agent.messages, so the model reads it on the customer's next message.
STOP_MESSAGE = ("Sorry, I could not finish looking into this right now. "
                "A Stout Store teammate will follow up with you.")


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
    """Log the stop with its detail, save both in agent.state, and return the customer's text."""
    logger.warning("stop_reason=%s | %s", reason.value, detail)
    agent.state.set(STATE_KEY, reason.value)
    agent.state.set(DETAIL_KEY, detail)
    return STOP_MESSAGE


class StopCondition(HookProvider):
    """Base class: clears the stop reason and resets per-run counters at the start of each run."""

    def register_hooks(self, registry: HookRegistry, **kwargs) -> None:
        registry.add_callback(BeforeInvocationEvent, self._start_run)

    def _start_run(self, event: BeforeInvocationEvent) -> None:
        event.agent.state.set(STATE_KEY, None)
        event.agent.state.set(DETAIL_KEY, None)
        self.reset()

    def reset(self) -> None:
        """Clear per-run counters. Subclasses override."""


class MaxIterations(StopCondition):
    """Allow at most `max_calls` completed model responses per run.

    Count responses (AfterModelCallEvent with a stop_response), not attempts: Strands fires
    BeforeModelCallEvent again for every retry of a throttled call, so counting there would
    let throttling use up the cap. The check still runs before each call.
    """

    def __init__(self, max_calls: int = 6):
        self.max_calls = max_calls
        self.responses = 0

    def register_hooks(self, registry: HookRegistry, **kwargs) -> None:
        super().register_hooks(registry)
        registry.add_callback(AfterModelCallEvent, self.after_model_call)
        registry.add_callback(BeforeModelCallEvent, self.before_model_call)

    def reset(self) -> None:
        self.responses = 0

    def after_model_call(self, event: AfterModelCallEvent) -> None:
        if event.stop_response is None:          # failed (for example throttled): not a response
            return
        if stop_reason(event.agent):             # our own stop message, not a model response
            return
        self.responses += 1

    def before_model_call(self, event: BeforeModelCallEvent) -> None:
        if event.cancel:                         # another condition already stopped the run
            return
        if self.responses >= self.max_calls:
            event.cancel = _record_stop(event.agent, StopReason.MAX_ITERATIONS,
                                        f"Reached {self.max_calls} model responses.")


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


# ---- circuit breaker ----------------------------------------------------------------------
CLOSED, OPEN, HALF_OPEN = "closed", "open", "half_open"
AVAILABILITY_ERRORS = {"store_unavailable"}   # the store is down; not a bad order id or SKU


def is_availability_failure(result: dict) -> bool:
    """True if a tool result says the store itself failed (not that the request was wrong)."""
    if result.get("status") != "error":
        return False
    for block in result.get("content", []):
        if isinstance(block.get("json"), dict) and block["json"].get("error") in AVAILABILITY_ERRORS:
            return True
    return False


class CircuitBreaker(StopCondition):
    """Protect the store API: stop calling it while it is down.

    The breaker keeps its state across runs (one breaker per agent, shared by every customer
    message), so a store outage costs `failure_threshold` failed calls once, not on every ticket.

      closed     normal. `failure_threshold` availability failures in a row open it.
      open       store calls are skipped (fail fast) and the run ends. After `cooldown_seconds`
                 the next store call is let through as a trial: half-open.
      half_open  one trial call. Success closes the breaker; failure opens it again.

    Only availability failures (AVAILABILITY_ERRORS) count. An input error such as
    "unknown_order" means the store answered, so it resets the count like a success.
    """

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: float = 30.0,
                 clock: Callable[[], float] = time.monotonic):
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.clock = clock
        self.state = CLOSED
        self.failures = 0          # availability failures in a row
        self.opened_at = 0.0

    def register_hooks(self, registry: HookRegistry, **kwargs) -> None:
        super().register_hooks(registry)
        registry.add_callback(BeforeToolCallEvent, self.before_tool_call)
        registry.add_callback(AfterToolCallEvent, self.after_tool_call)
        registry.add_callback(AfterToolsEvent, self.after_tools)

    def reset(self) -> None:
        """Nothing to reset per run: the breaker's state outlives a single customer message."""

    # helpers ------------------------------------------------------------------------------
    def _open(self) -> None:
        self.state, self.opened_at = OPEN, self.clock()
        logger.info("circuit=open after %d store failures in a row", self.failures)

    def _cooldown_over(self) -> bool:
        return self.clock() - self.opened_at >= self.cooldown_seconds

    # hooks ----------------------------------------------------------------------------------
    def before_tool_call(self, event: BeforeToolCallEvent) -> None:
        if self.state == OPEN and self._cooldown_over():
            self.state = HALF_OPEN                       # let this one call through as a trial
            logger.info("circuit=half_open: trying the store again")
        elif self.state == OPEN:
            event.cancel_tool = "store_unavailable: skipped, the store API is failing (circuit open)."

    def after_tool_call(self, event: AfterToolCallEvent) -> None:
        if event.cancel_message is not None:             # skipped by the open breaker: no store call
            return
        if is_availability_failure(event.result):
            self.failures += 1
            logger.info("tool=%s store unavailable (%d in a row)", event.tool_use["name"], self.failures)
            if self.state == HALF_OPEN or self.failures >= self.failure_threshold:
                self._open()
        else:                                            # success or input error: the store answered
            if self.state == HALF_OPEN:
                logger.info("circuit=closed: the store answered")
            self.state, self.failures = CLOSED, 0

    def after_tools(self, event: AfterToolsEvent) -> None:
        if not event.end_turn and self.state == OPEN:
            event.end_turn = _record_stop(
                event.agent, StopReason.CIRCUIT_OPEN,
                f"Store API unavailable: {self.failures} failures in a row; "
                f"retry after a {self.cooldown_seconds:.0f}s cool-down.")


def default_stopping_conditions() -> list[StopCondition]:
    """Sensible limits for one support question during the Black Friday rush."""
    return [MaxIterations(6), TokenBudget(2000), Timeout(30.0), CircuitBreaker(3)]
