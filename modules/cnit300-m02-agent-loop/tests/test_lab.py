"""Module 2 lab tests: the support agent loop and its stopping conditions.

Offline by default: the simulated Stout Store and ScriptedModel, no AWS account, no network,
no cost. One test_<name> per lab_tests.<name> in module.yaml, plus checks on StoreError
handling, retries, the circuit breaker's states, the demos, secrets, and content.md.

Which code is tested (the `impl` fixture):
    CNIT300_IMPL=solution   the reference in labs/solution (the default; CI and quality gates)
    CNIT300_IMPL=starter    YOUR work in labs/starter. Set this while you do the lab:
        PowerShell:  $env:CNIT300_IMPL = "starter"; python -m pytest tests -q
        bash:        CNIT300_IMPL=starter python -m pytest tests -q
    A finished starter passes the whole suite.

CI only: CNIT300_CHECK_STARTER=1 adds checks that the pristine starter has its TODOs and fails
the objective tests for the intended reason (ScriptExhausted: the runaway agent was never
stopped; check_inventory missing from the tool list; the saved conversation not resumed).

Opt-in live smoke test on Amazon Bedrock: see test_live_bedrock_smoke.
"""
from __future__ import annotations

import importlib
import logging
import os
import pathlib
import re
import socket
import sys
import threading
import time
import types

import pytest

MODULE_DIR = pathlib.Path(__file__).resolve().parents[1]
LABS = MODULE_DIR / "labs"

# Import lab code as packages from this module's labs/ (solution.*, starter.*). Other modules
# use the same package names, so drop any copies a previous test file imported.
for _name in [m for m in sys.modules
              if m.split(".")[0] in {"solution", "starter", "stout_store", "sim_model", "store_outage"}]:
    del sys.modules[_name]
sys.path.insert(0, str(LABS))

sim_model = importlib.import_module("sim_model")
stout_store = importlib.import_module("stout_store")
store_outage = importlib.import_module("store_outage")

ScriptedModel, ScriptExhausted, loop_forever = sim_model.ScriptedModel, sim_model.ScriptExhausted, sim_model.loop_forever
StoutStore, StoreOutage = stout_store.StoutStore, store_outage.StoreOutage
STOP_LOGGER = "stout.support_agent.stopping"

IMPL_NAME = os.environ.get("CNIT300_IMPL", "solution").strip().lower() or "solution"
CHECK_STARTER = os.environ.get("CNIT300_CHECK_STARTER") == "1"
ci_only = pytest.mark.skipif(not CHECK_STARTER, reason="CI-only starter check (CNIT300_CHECK_STARTER=1)")


def load_impl(name: str) -> types.SimpleNamespace:
    if name not in {"solution", "starter"}:
        raise ValueError(f"CNIT300_IMPL must be 'solution' or 'starter', not {name!r}")
    agent_mod = importlib.import_module(f"{name}.support_agent")
    stopping = importlib.import_module(f"{name}.stopping")
    return types.SimpleNamespace(name=name, agent_mod=agent_mod, stopping=stopping,
                                 build=agent_mod.build_support_agent, StopReason=stopping.StopReason,
                                 stop_reason=stopping.stop_reason, STOP_MESSAGE=stopping.STOP_MESSAGE)


@pytest.fixture(scope="session")
def impl() -> types.SimpleNamespace:
    """The implementation under test: labs/<CNIT300_IMPL>, solution by default."""
    return load_impl(IMPL_NAME)


# ---- helpers -----------------------------------------------------------------------------
def make_agent(impl, turns, stop_conditions=None, store=None, model=None, **model_kwargs):
    model = model or ScriptedModel(turns, **model_kwargs)
    agent = impl.build(model, store or StoutStore(), stop_conditions=stop_conditions)
    return agent, model


def tool_results(agent) -> list[dict]:
    """Every toolResult block in the conversation, oldest first."""
    return [b["toolResult"] for m in agent.messages for b in m["content"] if "toolResult" in b]


def tool_uses(agent) -> list[dict]:
    return [b["toolUse"] for m in agent.messages for b in m["content"] if "toolUse" in b]


def result_json(result: dict) -> dict:
    return result["content"][0]["json"]


def stop_logs(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == STOP_LOGGER and r.levelno == logging.WARNING]


def assert_neutral_stop(impl, agent, answer, reason):
    """The customer gets the neutral message; the reason and detail are in agent.state."""
    assert impl.stop_reason(agent) is reason
    assert str(answer).strip() == impl.STOP_MESSAGE
    assert not re.search(r"\d", impl.STOP_MESSAGE) and reason.value not in impl.STOP_MESSAGE
    assert agent.state.get("stop_detail")


class FakeClock:
    """Each read moves time forward by `step` seconds, so a timeout trips without sleeping."""

    def __init__(self, step: float):
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        t = self.now
        self.now += self.step
        return t


class ManualClock:
    """Time stands still until the test calls advance()."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


# ---- objective test bodies ---------------------------------------------------------------
# Each body takes the implementation, so the CI-only check below can run the same body on the
# pristine starter and confirm it fails for the intended reason.
def check_agent_calls_tool(impl):
    agent, model = make_agent(impl, [
        {"tool": "get_order", "input": {"order_id": "1042"}},
        {"text": "Order 1042 shipped on Nov 28 and should arrive Dec 2."},
        {"tool": "check_inventory", "input": {"sku": "CAP"}},
        {"text": "The Stout Cap is sold out until Dec 15."},
    ])
    answer = agent("Where is my order 1042?")
    assert sorted(model.requests[0]["tools"]) == ["check_inventory", "get_order"]
    assert "shipped" in str(answer)
    order = tool_results(agent)[0]
    assert order["status"] == "success" and result_json(order)["status"] == "shipped"

    answer = agent("Is the Stout Cap back in stock?")
    assert "Dec 15" in str(answer)
    uses = [(u["name"], u["input"]) for u in tool_uses(agent)]
    assert uses == [("get_order", {"order_id": "1042"}), ("check_inventory", {"sku": "CAP"})]
    stock = tool_results(agent)[1]
    assert stock["status"] == "success"
    assert result_json(stock)["in_stock"] is False and result_json(stock)["restock_date"] == "2026-12-15"
    assert model.calls == 4 and impl.stop_reason(agent) is None


def check_state_persists_across_turns(impl):
    agent, model = make_agent(impl, [
        {"tool": "get_order", "input": {"order_id": "1042"}},
        {"text": "Order 1042 shipped on Nov 28."},
        {"text": "It should arrive on Dec 2."},       # turn 2 answers from the conversation
    ])
    agent("Where is my order 1042?")
    after_turn_1 = len(agent.messages)
    answer = agent("When will it arrive?")
    assert "Dec 2" in str(answer)
    assert len(agent.messages) == after_turn_1 + 2  # the new question and the new answer
    sent = repr(model.requests[-1]["messages"])     # what the model saw on turn 2
    assert "Where is my order 1042?" in sent and "1Z999AA10000001042" in sent

    # The student-built part: resume the saved ticket in a new agent (build_support_agent's
    # history argument), as a server that builds one agent per request would.
    saved = agent.messages
    saved_len = len(saved)
    model2 = ScriptedModel([{"text": "Your tracking number is 1Z999AA10000001042."}])
    resumed = impl.build(model2, StoutStore(), history=saved)
    answer = resumed("Can you resend the tracking number?")
    sent = repr(model2.requests[0]["messages"])
    assert "Where is my order 1042?" in sent, "the resumed agent did not get the saved conversation"
    assert "1Z999AA10000001042" in sent and "When will it arrive?" in sent
    assert len(resumed.messages) == saved_len + 2
    assert len(saved) == saved_len, "resuming must copy the history, not change the saved list"


def check_stops_at_max_iterations(impl, caplog):
    agent, model = make_agent(impl, loop_forever("check_inventory", {"sku": "CAP"}, 50),
                              stop_conditions=[impl.stopping.MaxIterations(3)])
    answer = agent("Is the Stout Cap back in stock yet? Keep checking!")

    assert model.calls == 3 and len(model.turns) == 47      # stopped, not exhausted
    assert_neutral_stop(impl, agent, answer, impl.StopReason.MAX_ITERATIONS)
    assert len(stop_logs(caplog)) == 1 and "stop_reason=max_iterations" in stop_logs(caplog)[0]


def check_stops_at_token_budget(impl, caplog):
    # The model reports 400 + 100 = 500 tokens per call; the budget is 1000.
    agent, model = make_agent(impl, loop_forever("check_inventory", {"sku": "CAP"}, 50),
                              stop_conditions=[impl.stopping.TokenBudget(1000)],
                              input_tokens=400, output_tokens=100)
    answer = agent("Is the Stout Cap back in stock yet? Keep checking!")

    assert model.calls == 2
    assert agent.event_loop_metrics.accumulated_usage["totalTokens"] == 1000
    assert_neutral_stop(impl, agent, answer, impl.StopReason.TOKEN_BUDGET)
    assert "stop_reason=token_budget" in stop_logs(caplog)[0] and "Used 1000 of 1000" in stop_logs(caplog)[0]
    assert "1000" in agent.state.get("stop_detail")


def check_stops_at_timeout(impl, caplog):
    # Clock reads: run start = 0s, then 4s, 8s before calls 1 and 2, 12s before call 3 -> stop.
    clock = FakeClock(step=4.0)
    agent, model = make_agent(impl, loop_forever("check_inventory", {"sku": "CAP"}, 50),
                              stop_conditions=[impl.stopping.Timeout(seconds=10.0, clock=clock)])
    answer = agent("Is the Stout Cap back in stock yet? Keep checking!")

    assert model.calls == 2
    assert_neutral_stop(impl, agent, answer, impl.StopReason.TIMEOUT)
    assert "stop_reason=timeout" in stop_logs(caplog)[0]


def check_circuit_breaker_opens_after_failures(impl, caplog):
    store = StoreOutage(StoutStore(), down=True)
    breaker = impl.stopping.CircuitBreaker(failure_threshold=3, clock=ManualClock())
    agent, model = make_agent(impl, loop_forever("get_order", {"order_id": "1042"}, 50),
                              stop_conditions=[breaker], store=store)
    answer = agent("Where is order 1042? Try again until it works.")

    assert model.calls == 3 and store.calls == 3              # no model call after the 3rd failure
    assert [result_json(r)["error"] for r in tool_results(agent)] == ["store_unavailable"] * 3
    assert breaker.state == "open"
    assert_neutral_stop(impl, agent, answer, impl.StopReason.CIRCUIT_OPEN)
    assert "stop_reason=circuit_open" in stop_logs(caplog)[0]


# ---- obj1: the support agent -------------------------------------------------------------
def test_agent_calls_tool(impl):
    check_agent_calls_tool(impl)


def test_state_persists_across_turns(impl):
    check_state_persists_across_turns(impl)


def test_store_error_reaches_model_as_tool_result(impl):
    agent, model = make_agent(impl, [
        {"tool": "get_order", "input": {"order_id": "9999"}},
        {"text": "I could not find order 9999. Order ids are 4 digits, like 1042."},
    ])
    answer = agent("Where is order 9999?")               # no exception
    assert "could not find" in str(answer)
    result = tool_results(agent)[0]
    assert result["status"] == "error"
    assert result_json(result) == {
        "error": "unknown_order", "message": "No order '9999'. Order ids are 4 digits, like 1042."}
    # The model's second request carried that structured error back to it.
    last_sent = model.requests[1]["messages"][-1]["content"][0]["toolResult"]
    assert last_sent["status"] == "error" and result_json(last_sent)["error"] == "unknown_order"


def test_success_is_wrapped_as_explicit_tool_result(impl):
    tools = {t.tool_name: t for t in impl.agent_mod.make_store_tools(StoutStore())}
    out = tools["get_order"]("1042")                    # a @tool is still callable as a function
    assert out["status"] == "success" and set(out) == {"status", "content"}
    assert out["content"][0]["json"]["order_id"] == "1042"


# ---- obj2: stopping conditions -----------------------------------------------------------
@pytest.fixture
def stout_logs(caplog):
    caplog.set_level(logging.INFO, logger="stout")
    return caplog


def test_stops_at_max_iterations(impl, stout_logs):
    check_stops_at_max_iterations(impl, stout_logs)


def test_max_iterations_ignores_model_retries(impl):
    """A throttled attempt that Strands retries is not a model response, so it is not counted."""
    from strands import ModelRetryStrategy               # what Agent(retry_strategy=...) accepts
    from strands.types.exceptions import ModelThrottledException

    class ThrottledOnce(ScriptedModel):
        attempts = 0

        async def stream(self, *args, **kwargs):
            self.attempts += 1
            if self.attempts == 1:
                raise ModelThrottledException("ThrottlingException: slow down")
            async for chunk in super().stream(*args, **kwargs):
                yield chunk

    model = ThrottledOnce([{"tool": "check_inventory", "input": {"sku": "CAP"}},
                           {"text": "The Stout Cap is sold out until Dec 15."}])
    agent = impl.build(model, StoutStore(), stop_conditions=[impl.stopping.MaxIterations(2)],
                       retry_strategy=ModelRetryStrategy(max_attempts=3, initial_delay=0, max_delay=0))
    answer = agent("Is the Stout Cap back in stock?")

    assert model.attempts == 3 and model.calls == 2         # 1 throttled attempt + 2 responses
    assert "Dec 15" in str(answer) and impl.stop_reason(agent) is None


def test_stops_at_token_budget(impl, stout_logs):
    check_stops_at_token_budget(impl, stout_logs)


def test_stops_at_timeout(impl, stout_logs):
    check_stops_at_timeout(impl, stout_logs)


def test_timeout_uses_real_clock_by_default(impl):
    assert impl.stopping.Timeout().clock is time.monotonic


def test_zero_timeout_stops_before_first_call(impl):
    agent, model = make_agent(impl, loop_forever("check_inventory", {"sku": "CAP"}, 50),
                              stop_conditions=[impl.stopping.Timeout(seconds=0.0)])
    agent("Keep checking!")
    assert model.calls == 0 and impl.stop_reason(agent) is impl.StopReason.TIMEOUT


def test_circuit_breaker_opens_after_failures(impl, stout_logs):
    check_circuit_breaker_opens_after_failures(impl, stout_logs)


def test_open_breaker_fails_fast_on_next_message(impl):
    """The breaker is shared across customer messages: while open, the store is not called."""
    store = StoreOutage(StoutStore(), down=True)
    clock = ManualClock()
    breaker = impl.stopping.CircuitBreaker(failure_threshold=3, cooldown_seconds=30.0, clock=clock)
    agent, model = make_agent(impl, loop_forever("get_order", {"order_id": "1042"}, 3),
                              stop_conditions=[breaker], store=store)
    agent("Where is order 1042?")
    assert breaker.state == "open" and store.calls == 3

    clock.advance(10.0)                                        # still inside the cool-down
    model.turns = loop_forever("get_order", {"order_id": "1041"}, 5)
    answer = agent("And order 1041?")
    assert store.calls == 3                                    # skipped: no call to the store
    assert model.calls == 4                                    # one model call, then the run ends
    assert "circuit open" in tool_results(agent)[-1]["content"][0]["text"]
    assert_neutral_stop(impl, agent, answer, impl.StopReason.CIRCUIT_OPEN)


def test_circuit_breaker_half_open_recovers(impl):
    store = StoreOutage(StoutStore(), down=True)
    clock = ManualClock()
    breaker = impl.stopping.CircuitBreaker(failure_threshold=3, cooldown_seconds=30.0, clock=clock)
    agent, model = make_agent(impl, loop_forever("get_order", {"order_id": "1042"}, 3),
                              stop_conditions=[breaker], store=store)
    agent("Where is order 1042?")
    assert breaker.state == "open"

    store.down = False                                         # the store comes back
    clock.advance(31.0)                                        # cool-down over: next call is a trial
    model.turns = [{"tool": "get_order", "input": {"order_id": "1042"}},
                   {"text": "Order 1042 shipped on Nov 28."}]
    answer = agent("Any luck with order 1042?")
    assert store.calls == 4 and "shipped" in str(answer)
    assert breaker.state == "closed" and breaker.failures == 0 and impl.stop_reason(agent) is None


def test_circuit_breaker_half_open_failure_reopens(impl):
    store = StoreOutage(StoutStore(), down=True)
    clock = ManualClock()
    breaker = impl.stopping.CircuitBreaker(failure_threshold=3, cooldown_seconds=30.0, clock=clock)
    agent, model = make_agent(impl, loop_forever("get_order", {"order_id": "1042"}, 3),
                              stop_conditions=[breaker], store=store)
    agent("Where is order 1042?")

    clock.advance(31.0)                                        # trial call, but the store is still down
    model.turns = loop_forever("get_order", {"order_id": "1042"}, 5)
    answer = agent("Any luck with order 1042?")
    assert store.calls == 4                                    # exactly one trial call
    assert breaker.state == "open" and breaker.opened_at == clock.now
    assert_neutral_stop(impl, agent, answer, impl.StopReason.CIRCUIT_OPEN)


def test_circuit_breaker_ignores_input_errors(impl):
    """Bad order ids are the request's fault, not the store's: they must not open the breaker."""
    turns = loop_forever("get_order", {"order_id": "9999"}, 5) + [{"text": "I could not find that order."}]
    breaker = impl.stopping.CircuitBreaker(failure_threshold=3, clock=ManualClock())
    agent, model = make_agent(impl, turns, stop_conditions=[breaker])
    answer = agent("Where is order 9999?")
    assert [result_json(r)["error"] for r in tool_results(agent)] == ["unknown_order"] * 5
    assert "could not find" in str(answer)
    assert breaker.state == "closed" and impl.stop_reason(agent) is None


def test_circuit_breaker_resets_on_success(impl):
    # Store calls 1, 2, 4, 5 fail; call 3 succeeds and resets the count, so 3 in a row never happens.
    store = StoreOutage(StoutStore(), failing_calls={1, 2, 4, 5})
    call = {"tool": "get_order", "input": {"order_id": "1042"}}
    breaker = impl.stopping.CircuitBreaker(failure_threshold=3, clock=ManualClock())
    agent, model = make_agent(impl, [call] * 5 + [{"text": "Order 1042 shipped."}],
                              stop_conditions=[breaker], store=store)
    answer = agent("Check my order.")
    assert str(answer).strip() == "Order 1042 shipped." and impl.stop_reason(agent) is None
    assert breaker.state == "closed" and breaker.failures == 2


def test_stop_reasons_are_distinct_and_reset_each_run(impl):
    assert len({r.value for r in impl.StopReason}) == 4
    agent, model = make_agent(impl, loop_forever("check_inventory", {"sku": "CAP"}, 2) + [{"text": "Sold out."}],
                              stop_conditions=[impl.stopping.MaxIterations(1)])
    agent("Is the cap in stock?")
    assert impl.stop_reason(agent) is impl.StopReason.MAX_ITERATIONS
    model.turns = [{"text": "The Stout Cap is due back Dec 15."}]
    agent("Any news?")                                         # a new run starts clean
    assert impl.stop_reason(agent) is None and agent.state.get("stop_detail") is None


def test_default_conditions_stop_a_runaway_agent(impl):
    agent, model = make_agent(impl, loop_forever("check_inventory", {"sku": "CAP"}, 50))  # default limits
    agent("Is the Stout Cap back in stock yet? Keep checking!")
    assert impl.stop_reason(agent) is impl.StopReason.MAX_ITERATIONS and model.calls == 6


# ---- built-in limits, for comparison (solution only: not a student TODO) ------------------
def test_builtin_limits_report_their_own_stop_reason():
    solution = load_impl("solution")
    builtin = importlib.import_module("solution.builtin_limits")

    model = ScriptedModel(loop_forever("check_inventory", {"sku": "CAP"}, 50))
    agent = solution.build(model, StoutStore(), stop_conditions=[])
    result = builtin.ask_with_limits(agent, "Keep checking!", turns=3)
    assert result.stop_reason == "limit_turns" and model.calls == 3

    already_set = threading.Event()
    already_set.set()
    result = builtin.ask_with_deadline(agent, "Any news?", seconds=30.0, cancel_signal=already_set)
    assert result.stop_reason == "cancelled"

    agent.cancel()                                             # idle agent: cancels the next run
    assert agent("And now?").stop_reason == "cancelled"
    result = builtin.ask_with_limits(agent, "One more time?", turns=1)  # the agent is reusable afterwards
    assert result.stop_reason == "limit_turns"


# ---- starter, demo, offline, security, content -------------------------------------------
def test_starter_imports_and_answers_order_question():
    starter = load_impl("starter")
    model = ScriptedModel([{"tool": "get_order", "input": {"order_id": "1042"}},
                           {"text": "Order 1042 shipped on Nov 28."}])
    agent = starter.build(model, StoutStore())
    assert "shipped" in str(agent("Where is my order 1042?"))


@ci_only
def test_pristine_starter_shape():
    starter = load_impl("starter")
    model = ScriptedModel([{"text": "Hello."}])
    starter.build(model, StoutStore())("Hi")
    assert model.requests[0]["tools"] == ["get_order"]        # check_inventory is the student's TODO
    stopping_text = (LABS / "starter" / "stopping.py").read_text(encoding="utf-8")
    agent_text = (LABS / "starter" / "support_agent.py").read_text(encoding="utf-8")
    assert stopping_text.count("TODO") >= 8 and agent_text.count("TODO") >= 2


PRISTINE_STOP_CHECKS = {
    "stops_at_max_iterations": check_stops_at_max_iterations,
    "stops_at_token_budget": check_stops_at_token_budget,
    "stops_at_timeout": check_stops_at_timeout,
    "circuit_breaker_opens_after_failures": check_circuit_breaker_opens_after_failures,
}


@ci_only
@pytest.mark.parametrize("name", sorted(PRISTINE_STOP_CHECKS))
def test_pristine_starter_runs_away(name, caplog):
    """Nothing stops the pristine starter: the runaway script runs out instead."""
    caplog.set_level(logging.INFO, logger="stout")
    with pytest.raises(Exception) as excinfo:
        PRISTINE_STOP_CHECKS[name](load_impl("starter"), caplog)
    # Strands wraps a model error in EventLoopException; the model's own error is the cause.
    chain, err = [], excinfo.value
    while err is not None:
        chain.append(err)
        err = err.__cause__
    assert any(isinstance(e, ScriptExhausted) for e in chain), f"failed for another reason: {excinfo.value!r}"


@ci_only
def test_pristine_starter_lacks_check_inventory():
    with pytest.raises(AssertionError, match="check_inventory"):
        check_agent_calls_tool(load_impl("starter"))


@ci_only
def test_pristine_starter_does_not_resume_history():
    with pytest.raises(AssertionError, match="did not get the saved conversation"):
        check_state_persists_across_turns(load_impl("starter"))


def test_demo_runs_offline(impl, capsys, monkeypatch):
    real_connect = socket.socket.connect

    def loopback_only(sock, address, *args):
        # asyncio's event loop on Windows talks to itself over 127.0.0.1; anything else is network.
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in {"127.0.0.1", "::1", "localhost"}:
            raise AssertionError(f"the offline lab tried to connect to {address!r}")
        return real_connect(sock, address, *args)

    monkeypatch.setattr(socket.socket, "connect", loopback_only)
    impl.agent_mod.demo()
    out = capsys.readouterr().out
    assert "shipped" in out and "Dec 15" in out
    assert "Model calls: 4" in out and "Tokens used: 720" in out


def test_builtin_limits_demo_runs_offline(capsys):
    importlib.import_module("solution.builtin_limits").demo()
    out = capsys.readouterr().out
    assert "stop_reason=limit_turns" in out and out.count("stop_reason=cancelled") == 2


SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),                           # AWS access key id
    re.compile(r"ASIA[0-9A-Z]{16}"),                           # AWS temporary key id
    re.compile(r"(?i)aws_secret_access_key\s*[=:]\s*\S{20,}"),
    re.compile(r"(?i)aws_session_token\s*[=:]\s*\S{20,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),                  # Anthropic API key
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]


def test_no_hardcoded_secrets():
    files = [p for d in (LABS, MODULE_DIR / "tests") for p in d.rglob("*")
             if p.is_file() and p.suffix in {".py", ".md", ".yaml", ".yml", ".json", ".txt", ".cfg", ".ini"}]
    files += [MODULE_DIR / "content.md", MODULE_DIR / "module.yaml"]
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pat in SECRET_PATTERNS:
            assert not pat.search(text), f"possible secret in {path.relative_to(MODULE_DIR)}: {pat.pattern}"


def test_content_md_matches_lab_files():
    content = (MODULE_DIR / "content.md").read_text(encoding="utf-8")
    if content.strip() in {"", "# placeholder"}:
        pytest.skip("content.md is still a placeholder")
    solution = "\n".join(p.read_text(encoding="utf-8").replace("\r\n", "\n")
                         for p in sorted((LABS / "solution").glob("*.py")))
    blocks = re.findall(r"```python\n(.*?)```", content.replace("\r\n", "\n"), flags=re.S)
    assert blocks, "content.md shows no python code"
    for block in blocks:
        assert block.strip() in solution, f"code in content.md is not in labs/solution:\n{block[:200]}"


@pytest.mark.skipif(os.environ.get("CNIT300_LIVE") != "1", reason="live Bedrock run is opt-in (CNIT300_LIVE=1)")
def test_live_bedrock_smoke(impl):
    """Opt-in: one real question to Amazon Bedrock. Ungraded; it creates no AWS resources.

    Sign in with your own AWS login (`aws login` or IAM Identity Center / `aws sso login`).
    Never put access keys in a file or in this repo.

        CNIT300_LIVE=1
        CNIT300_BEDROCK_MODEL_ID=us.amazon.nova-micro-v1:0   (a low-cost inference profile)
        CNIT300_BEDROCK_REGION=us-east-1                     (optional; the default)

    Many current models must be called through an inference profile (the "us." prefix), not
    the base model id. Serverless models are enabled by default; IAM controls access.

    IAM: the agent streams, so your role needs one action, bedrock:InvokeModelWithResponseStream,
    on the inference profile ARN and on the foundation-model ARNs it routes to, for example
        arn:aws:bedrock:us-east-1:<account-id>:inference-profile/us.amazon.nova-micro-v1:0
        arn:aws:bedrock:*::foundation-model/amazon.nova-micro-v1:0

    Cost bound: MaxIterations(3) is the binding limit: at most 3 model calls, each sending well
    under 2,000 input tokens (system prompt, two tool specs, short history) and returning at
    most 256 tokens; TokenBudget(4000) is a second guard. That is under 7,000 tokens: a
    small fraction of a cent at Nova Micro's on-demand price (check
    https://aws.amazon.com/bedrock/pricing/ for the model you pick). Retries are off, so
    throttling fails the test instead of retrying.
    """
    model_id = os.environ.get("CNIT300_BEDROCK_MODEL_ID")
    if not model_id:
        pytest.skip("set CNIT300_BEDROCK_MODEL_ID to a model or inference profile enabled in your account")
    from strands.models import BedrockModel

    model = BedrockModel(model_id=model_id, region_name=os.environ.get("CNIT300_BEDROCK_REGION", "us-east-1"),
                         max_tokens=256, temperature=0.0)
    s = impl.stopping
    agent = impl.build(model, StoutStore(), retry_strategy=None, stop_conditions=[
        s.MaxIterations(3), s.TokenBudget(4000), s.Timeout(60.0), s.CircuitBreaker(3)])
    answer = agent("Where is my order 1042?")
    assert any(u["name"] == "get_order" for u in tool_uses(agent))
    assert "ship" in str(answer).lower() or impl.stop_reason(agent) is not None
