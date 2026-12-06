"""Module 2 lab tests: the support agent loop and its stopping conditions.

Offline by default: the simulated Stout Store and ScriptedModel, no AWS account, no network,
no cost. One test_<name> per lab_tests.<name> in module.yaml, plus checks on the starter,
StoreError handling, the demo, secrets, and content.md.

Opt-in live smoke test on Amazon Bedrock (uses YOUR AWS login; a few cents at most; creates no
AWS resources, so there is nothing to clean up):
    set CNIT300_LIVE=1 and CNIT300_BEDROCK_MODEL_ID=<a model id enabled in your account>
"""
from __future__ import annotations

import importlib
import logging
import os
import pathlib
import re
import socket
import sys

import pytest

MODULE_DIR = pathlib.Path(__file__).resolve().parents[1]
LABS = MODULE_DIR / "labs"

# Import lab code as packages from this module's labs/ (solution.*, starter.*). Other modules
# use the same package names, so drop any copies a previous test file imported.
for _name in [m for m in sys.modules
              if m.split(".")[0] in {"solution", "starter", "stout_store", "sim_model"}]:
    del sys.modules[_name]
sys.path.insert(0, str(LABS))

sim_model = importlib.import_module("sim_model")
stout_store = importlib.import_module("stout_store")
agent_mod = importlib.import_module("solution.support_agent")
stopping = importlib.import_module("solution.stopping")

ScriptedModel, loop_forever = sim_model.ScriptedModel, sim_model.loop_forever
StoutStore = stout_store.StoutStore
build_support_agent = agent_mod.build_support_agent
StopReason, stop_reason = stopping.StopReason, stopping.stop_reason
STOP_LOGGER = "stout.support_agent.stopping"


# ---- helpers -----------------------------------------------------------------------------
def make_agent(turns, stop_conditions=None, **model_kwargs):
    model = ScriptedModel(turns, **model_kwargs)
    agent = build_support_agent(model, StoutStore(), stop_conditions=stop_conditions)
    return agent, model


def tool_results(agent) -> list[dict]:
    """Every toolResult block in the conversation, oldest first."""
    return [b["toolResult"] for m in agent.messages for b in m["content"] if "toolResult" in b]


def tool_uses(agent) -> list[dict]:
    return [b["toolUse"] for m in agent.messages for b in m["content"] if "toolUse" in b]


def stop_logs(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == STOP_LOGGER and r.levelno == logging.WARNING]


class FakeClock:
    """Each read moves time forward by `step` seconds, so a timeout trips without sleeping."""

    def __init__(self, step: float):
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        t = self.now
        self.now += self.step
        return t


# ---- obj1: the support agent -------------------------------------------------------------
def test_agent_calls_tool():
    agent, model = make_agent([
        {"tool": "get_order", "input": {"order_id": "1042"}},
        {"text": "Order 1042 shipped on Nov 28 and should arrive Dec 2."},
        {"tool": "check_inventory", "input": {"sku": "CAP"}},
        {"text": "The Stout Cap is sold out until Dec 15."},
    ])
    answer = agent("Where is my order 1042?")
    assert sorted(model.requests[0]["tools"]) == ["check_inventory", "get_order"]
    assert "shipped" in str(answer)
    order = tool_results(agent)[0]
    assert order["status"] == "success" and '"status": "shipped"' in order["content"][0]["text"]

    answer = agent("Is the Stout Cap back in stock?")
    assert "Dec 15" in str(answer)
    uses = [(u["name"], u["input"]) for u in tool_uses(agent)]
    assert uses == [("get_order", {"order_id": "1042"}), ("check_inventory", {"sku": "CAP"})]
    stock = tool_results(agent)[1]["content"][0]["text"]
    assert '"in_stock": false' in stock and '"restock_date": "2026-12-15"' in stock
    assert model.calls == 4 and stop_reason(agent) is None


def test_state_persists_across_turns():
    agent, model = make_agent([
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
    assert "Where is my order 1042?" in sent         # turn 1's question
    assert "1Z999AA10000001042" in sent              # turn 1's tool result (tracking number)
    assert "When will it arrive?" in sent


def test_store_error_reaches_model_as_tool_result():
    agent, model = make_agent([
        {"tool": "get_order", "input": {"order_id": "9999"}},
        {"text": "I could not find order 9999. Order ids are 4 digits, like 1042."},
    ])
    answer = agent("Where is order 9999?")               # no exception
    assert "could not find" in str(answer)
    result = tool_results(agent)[0]
    assert result["status"] == "error"
    assert result["content"][0]["json"] == {
        "error": "unknown_order", "message": "No order '9999'. Order ids are 4 digits, like 1042."}
    # The model's second request carried that structured error back to it.
    last_sent = model.requests[1]["messages"][-1]["content"][0]["toolResult"]
    assert last_sent["status"] == "error" and last_sent["content"][0]["json"]["error"] == "unknown_order"


# ---- obj2: stopping conditions -----------------------------------------------------------
def test_stops_at_max_iterations(caplog):
    caplog.set_level(logging.INFO, logger="stout")
    agent, model = make_agent(loop_forever("check_inventory", {"sku": "CAP"}, 50),
                              stop_conditions=[stopping.MaxIterations(3)])
    answer = agent("Is the Stout Cap back in stock yet? Keep checking!")

    assert model.calls == 3 and len(model.turns) == 47      # stopped, not exhausted
    assert stop_reason(agent) is StopReason.MAX_ITERATIONS
    assert "[stopped: max_iterations]" in str(answer)
    assert len(stop_logs(caplog)) == 1 and "stop_reason=max_iterations" in stop_logs(caplog)[0]


def test_stops_at_token_budget(caplog):
    caplog.set_level(logging.INFO, logger="stout")
    # The model reports 400 + 100 = 500 tokens per call; the budget is 1000.
    agent, model = make_agent(loop_forever("check_inventory", {"sku": "CAP"}, 50),
                              stop_conditions=[stopping.TokenBudget(1000)],
                              input_tokens=400, output_tokens=100)
    answer = agent("Is the Stout Cap back in stock yet? Keep checking!")

    assert model.calls == 2
    assert agent.event_loop_metrics.accumulated_usage["totalTokens"] == 1000
    assert stop_reason(agent) is StopReason.TOKEN_BUDGET
    assert "[stopped: token_budget]" in str(answer)
    assert "stop_reason=token_budget" in stop_logs(caplog)[0] and "Used 1000 of 1000" in stop_logs(caplog)[0]


def test_stops_at_timeout(caplog):
    caplog.set_level(logging.INFO, logger="stout")
    # Clock reads: run start = 0s, then 4s, 8s before calls 1 and 2, 12s before call 3 -> stop.
    clock = FakeClock(step=4.0)
    agent, model = make_agent(loop_forever("check_inventory", {"sku": "CAP"}, 50),
                              stop_conditions=[stopping.Timeout(seconds=10.0, clock=clock)])
    answer = agent("Is the Stout Cap back in stock yet? Keep checking!")

    assert model.calls == 2
    assert stop_reason(agent) is StopReason.TIMEOUT
    assert "[stopped: timeout]" in str(answer)
    assert "stop_reason=timeout" in stop_logs(caplog)[0]


def test_timeout_uses_real_clock_by_default():
    agent, model = make_agent(loop_forever("check_inventory", {"sku": "CAP"}, 50),
                              stop_conditions=[stopping.Timeout(seconds=0.0)])
    agent("Keep checking!")
    assert model.calls == 0 and stop_reason(agent) is StopReason.TIMEOUT


def test_circuit_breaker_opens_after_failures(caplog):
    caplog.set_level(logging.INFO, logger="stout")
    agent, model = make_agent(loop_forever("get_order", {"order_id": "9999"}, 50),
                              stop_conditions=[stopping.CircuitBreaker(3)])
    answer = agent("Where is order 9999? Try again until it works.")

    assert model.calls == 3                                   # no model call after the 3rd failure
    assert [r["status"] for r in tool_results(agent)] == ["error"] * 3
    assert stop_reason(agent) is StopReason.CIRCUIT_OPEN
    assert "[stopped: circuit_open]" in str(answer)
    assert "stop_reason=circuit_open" in stop_logs(caplog)[0]


def test_circuit_breaker_resets_on_success():
    bad, good = {"tool": "get_order", "input": {"order_id": "9999"}}, {"tool": "get_order", "input": {"order_id": "1042"}}
    agent, model = make_agent([bad, bad, good, bad, bad, {"text": "Order 1042 shipped."}],
                              stop_conditions=[stopping.CircuitBreaker(3)])
    answer = agent("Check my orders.")
    assert str(answer).strip() == "Order 1042 shipped." and stop_reason(agent) is None


def test_stop_reasons_are_distinct_and_reset_each_run():
    assert len({r.value for r in StopReason}) == 4
    agent, model = make_agent(loop_forever("check_inventory", {"sku": "CAP"}, 2) + [{"text": "Sold out."}],
                              stop_conditions=[stopping.MaxIterations(1)])
    agent("Is the cap in stock?")
    assert stop_reason(agent) is StopReason.MAX_ITERATIONS
    model.turns = [{"text": "The Stout Cap is due back Dec 15."}]
    agent("Any news?")                                         # a new run starts clean
    assert stop_reason(agent) is None


def test_default_conditions_stop_a_runaway_agent():
    agent, model = make_agent(loop_forever("check_inventory", {"sku": "CAP"}, 50))  # default limits
    agent("Is the Stout Cap back in stock yet? Keep checking!")
    assert stop_reason(agent) is StopReason.MAX_ITERATIONS and model.calls == 6


# ---- starter, demo, offline, security, content -------------------------------------------
def test_starter_imports_and_answers_order_question():
    starter = importlib.import_module("starter.support_agent")
    importlib.import_module("starter.stopping")
    model = ScriptedModel([{"tool": "get_order", "input": {"order_id": "1042"}},
                           {"text": "Order 1042 shipped on Nov 28."}])
    agent = starter.build_support_agent(model, StoutStore())
    assert "shipped" in str(agent("Where is my order 1042?"))
    assert model.requests[0]["tools"] == ["get_order"]        # check_inventory is the student's TODO
    text = (LABS / "starter" / "stopping.py").read_text(encoding="utf-8")
    assert text.count("TODO") >= 4


def test_demo_runs_offline(capsys, monkeypatch):
    real_connect = socket.socket.connect

    def loopback_only(sock, address, *args):
        # asyncio's event loop on Windows talks to itself over 127.0.0.1; anything else is network.
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in {"127.0.0.1", "::1", "localhost"}:
            raise AssertionError(f"the offline lab tried to connect to {address!r}")
        return real_connect(sock, address, *args)

    monkeypatch.setattr(socket.socket, "connect", loopback_only)
    agent_mod.demo()
    out = capsys.readouterr().out
    assert "shipped" in out and "Dec 15" in out
    assert "Model calls: 4" in out and "Tokens used: 720" in out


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
def test_live_bedrock_smoke():
    model_id = os.environ.get("CNIT300_BEDROCK_MODEL_ID")
    if not model_id:
        pytest.skip("set CNIT300_BEDROCK_MODEL_ID to a model enabled in your account")
    from strands.models import BedrockModel

    model = BedrockModel(model_id=model_id, max_tokens=512)
    agent = build_support_agent(model, StoutStore(), stop_conditions=[
        stopping.MaxIterations(4), stopping.TokenBudget(6000), stopping.Timeout(60.0), stopping.CircuitBreaker(3)])
    answer = agent("Where is my order 1042?")
    assert any(u["name"] == "get_order" for u in tool_uses(agent))
    assert "ship" in str(answer).lower() or stop_reason(agent) is not None
