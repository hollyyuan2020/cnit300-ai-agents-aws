"""Module 3 lab tests: the Stout Store's tools as a reliable MCP server, and the agent as its client.

Offline by default: the simulated Stout Store and ScriptedModel, no AWS account, no network, no
cost. Every MCP test starts the real store server as a child process and talks to it over stdio,
with a real MCP handshake. One test_<name> per lab_tests.<name> in module.yaml, plus checks on the
pinned protocol version, malformed records, the demo, secrets, and content.md.

Which code is tested (the `impl` fixture):
    CNIT300_IMPL=solution   the reference in labs/solution (the default; CI and quality gates)
    CNIT300_IMPL=starter    YOUR work in labs/starter. Set this while you do the lab:
        PowerShell:  $env:CNIT300_IMPL = "starter"; python -m pytest tests -q
        bash:        CNIT300_IMPL=starter python -m pytest tests -q
    A finished starter passes the whole suite.

CI only: CNIT300_CHECK_STARTER=1 adds checks that the pristine starter is checkpoint 02 plus this
module's TODOs, and that it fails the objective tests for the intended reason (three tools
missing, errors without an action, no MCP tools for the agent, no faults injected).

Servers are always stopped: every client is used in a with-block or a fixture, and the MCP SDK
closes the server's stdin, waits, then kills its process tree. A session-end check fails the run
if a store server outlives it.
"""
from __future__ import annotations

import importlib
import itertools
import json
import logging
import os
import pathlib
import re
import socket
import subprocess
import sys
import time
import types

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters, stdio_client
from mcp.shared.exceptions import MCPError
from mcp.types import UNSUPPORTED_PROTOCOL_VERSION
from strands.tools.mcp import MCPAgentTool, MCPClient

MODULE_DIR = pathlib.Path(__file__).resolve().parents[1]
LABS = MODULE_DIR / "labs"
M02_SOLUTION = MODULE_DIR.parent / "cnit300-m02-agent-loop" / "labs" / "solution"

# Lab code is imported as packages from this module's labs/ (solution.*, starter.*). Every module
# uses the same package names, so nothing is imported at collection time: labs_on_path puts this
# module's labs/ on sys.path only while these tests run, then restores sys.path and sys.modules.
LAB_PACKAGES = {"solution", "starter", "stout_store", "sim_model", "store_outage"}
ScriptedModel = ScriptExhausted = loop_forever = StoutStore = StoreError = None    # set by labs_on_path


def purge_lab_modules() -> None:
    for name in [m for m in sys.modules if m.split(".")[0] in LAB_PACKAGES]:
        del sys.modules[name]


@pytest.fixture(scope="module", autouse=True)
def labs_on_path():
    global ScriptedModel, ScriptExhausted, loop_forever, StoutStore, StoreError
    saved_path = list(sys.path)
    purge_lab_modules()
    sys.path.insert(0, str(LABS))
    sim_model = importlib.import_module("sim_model")
    stout_store = importlib.import_module("stout_store")
    ScriptedModel, ScriptExhausted, loop_forever = sim_model.ScriptedModel, sim_model.ScriptExhausted, sim_model.loop_forever
    StoutStore, StoreError = stout_store.StoutStore, stout_store.StoreError
    yield
    purge_lab_modules()
    sys.path[:] = saved_path


PINNED_PROTOCOL = "2026-07-28"          # the MCP revision mcp 2.3.0 + Strands 1.69.0 negotiate
TOOLS = ["check_inventory", "get_order", "issue_refund", "start_return"]
SKUS = ["TSHIRT", "MUG", "NOTEBOOK", "CAP", "USB", "HEADPHONES"]

IMPL_NAME = os.environ.get("CNIT300_IMPL", "solution").strip().lower() or "solution"
CHECK_STARTER = os.environ.get("CNIT300_CHECK_STARTER") == "1"
ci_only = pytest.mark.skipif(not CHECK_STARTER, reason="CI-only starter check (CNIT300_CHECK_STARTER=1)")


def load_impl(name: str) -> types.SimpleNamespace:
    if name not in {"solution", "starter"}:
        raise ValueError(f"CNIT300_IMPL must be 'solution' or 'starter', not {name!r}")
    agent_mod = importlib.import_module(f"{name}.support_agent")
    stopping = importlib.import_module(f"{name}.stopping")
    store_client = importlib.import_module(f"{name}.store_client")
    return types.SimpleNamespace(name=name, agent_mod=agent_mod, stopping=stopping, store_client=store_client,
                                 build=agent_mod.build_support_agent, StopReason=stopping.StopReason,
                                 stop_reason=stopping.stop_reason, STOP_MESSAGE=stopping.STOP_MESSAGE)


@pytest.fixture(scope="module")
def impl(labs_on_path) -> types.SimpleNamespace:
    """The implementation under test: labs/<CNIT300_IMPL>, solution by default."""
    return load_impl(IMPL_NAME)


# ---- no orphaned servers -------------------------------------------------------------------
def child_python_pids() -> set[int]:
    """Python processes this test run started that are still alive."""
    if sys.platform == "win32":
        query = (f"Get-CimInstance Win32_Process -Filter \"ParentProcessId={os.getpid()} and "
                 f"Name like 'python%'\" | ForEach-Object {{ $_.ProcessId }}")
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", query],
                             capture_output=True, text=True, timeout=60).stdout
    else:
        out = subprocess.run(["ps", "-o", "pid=", "--ppid", str(os.getpid())],
                             capture_output=True, text=True, timeout=60).stdout
    return {int(p) for p in out.split() if p.isdigit()}


@pytest.fixture(scope="session", autouse=True)
def no_orphaned_servers():
    """Set up first, torn down last: after every client has stopped, no server may be left."""
    yield
    deadline = time.monotonic() + 5
    while (alive := child_python_pids()) and time.monotonic() < deadline:
        time.sleep(0.5)
    assert not alive, f"store server processes outlived the tests: {sorted(alive)}"


# ---- helpers -------------------------------------------------------------------------------
def server_params(impl_name: str, *flags: str) -> StdioServerParameters:
    """Start <impl>.store_server directly (not through the student's client code)."""
    return StdioServerParameters(command=sys.executable, args=["-m", f"{impl_name}.store_server", *flags],
                                 cwd=str(LABS))


class ToolCaller:
    """Calls the server's tools through a plain Strands MCPClient and decodes the JSON answers."""

    def __init__(self, client: MCPClient):
        self.client, self._ids = client, itertools.count(1)

    def raw(self, name: str, **arguments) -> dict:
        return self.client.call_tool_sync(f"test-{next(self._ids)}", name, arguments)

    def __call__(self, name: str, **arguments) -> tuple[str, dict]:
        """(status, body) for one tool call. The body must be a JSON object."""
        result = self.raw(name, **arguments)
        text = " ".join(b.get("text", "") for b in result["content"])
        try:
            body = json.loads(text)
        except ValueError:
            body = None
        assert isinstance(body, dict), f"{name} did not return a structured (JSON) result: {text[:300]}"
        return result["status"], body


def start_caller(impl_name: str, *flags: str) -> tuple[MCPClient, ToolCaller]:
    client = MCPClient(lambda: stdio_client(server_params(impl_name, *flags)), startup_timeout=30)
    client.start()
    return client, ToolCaller(client)


@pytest.fixture(scope="module")
def store(impl):
    """One healthy store server for the schema, validation and error tests."""
    client, caller = start_caller(impl.name)
    try:
        yield caller
    finally:
        client.stop(None, None, None)


def tool_results(agent) -> list[dict]:
    """Every toolResult block in the conversation, oldest first."""
    return [b["toolResult"] for m in agent.messages for b in m["content"] if "toolResult" in b]


def tool_uses(agent) -> list[dict]:
    return [b["toolUse"] for m in agent.messages for b in m["content"] if "toolUse" in b]


def result_json(result: dict) -> dict:
    block = result["content"][0]
    assert "json" in block, f"the agent got text, not the server's JSON: {block}"
    return block["json"]


def assert_error(status: str, body: dict, code: str, action: str) -> None:
    assert status == "error", f"expected an error result, got {status}: {body}"
    assert "action" in body, f"the error has no action for the agent: {body}"
    assert body["error"] == code and body["action"] == action, body
    assert set(body) == {"error", "message", "action"} and body["message"], body


# ---- objective test bodies -----------------------------------------------------------------
# Each body takes the implementation (or a caller for its server), so the CI-only checks below
# can run the same body on the pristine starter and confirm it fails for the intended reason.
async def handshake(params: StdioServerParameters, modern: bool = True):
    """A real MCP handshake over stdio with the mcp SDK. Returns (protocol version, tools)."""
    async with stdio_client(params) as (read, write, *_):
        async with ClientSession(read, write) as session:
            if modern:
                await session.discover()       # 2026-07-28: server/discover, as Strands does
            else:
                await session.initialize()     # the older initialize handshake
            return session.protocol_version, (await session.list_tools()).tools


def check_server_lists_tools(impl_name: str):
    version, tools = anyio.run(handshake, server_params(impl_name))
    assert version == PINNED_PROTOCOL
    schemas = {t.name: t.input_schema for t in tools}
    assert sorted(schemas) == TOOLS, (f"the server lists {sorted(schemas)}; it must also list "
                                      f"check_inventory, start_return and issue_refund")
    assert all(t.description for t in tools), "every tool needs a description the agent can read"

    order_id = schemas["get_order"]["properties"]["order_id"]
    assert schemas["get_order"]["required"] == ["order_id"]
    assert order_id["type"] == "string" and re.fullmatch(order_id["pattern"], "1042")
    assert not re.fullmatch(order_id["pattern"], "42")
    assert schemas["check_inventory"]["properties"]["sku"]["enum"] == SKUS
    assert set(schemas["start_return"]["required"]) == {"order_id", "sku", "reason"}
    assert schemas["start_return"]["properties"]["reason"]["maxLength"] == 200
    refund = schemas["issue_refund"]
    assert set(refund["required"]) == {"return_id", "amount_cents"}
    assert refund["properties"]["amount_cents"]["type"] == "integer"
    assert refund["properties"]["amount_cents"]["exclusiveMinimum"] == 0
    assert re.fullmatch(refund["properties"]["return_id"]["pattern"], "RET001")


def check_rejects_invalid_arguments(store):
    bad_calls = [
        ("get_order", {"order_id": "42"}, "order_id"),                  # not 4 digits
        ("get_order", {"order_id": "1042; DROP TABLE"}, "order_id"),
        ("get_order", {}, "order_id"),                                  # missing
        ("check_inventory", {"sku": "HAT"}, "sku"),                     # not a Stout SKU
        ("check_inventory", {"sku": "cap"}, "sku"),                     # SKUs are exact
        ("start_return", {"order_id": "1041", "sku": "TSHIRT", "reason": "x" * 201}, "reason"),
        ("issue_refund", {"return_id": "RET001", "amount_cents": -500}, "amount_cents"),
        ("issue_refund", {"return_id": "RET001", "amount_cents": 0}, "amount_cents"),
        ("issue_refund", {"return_id": "RET001", "amount_cents": 14.5}, "amount_cents"),
        ("issue_refund", {"return_id": "RET001", "amount_cents": "1400"}, "amount_cents"),  # strict
        ("issue_refund", {"return_id": "1", "amount_cents": 100}, "return_id"),
    ]
    for name, arguments, field in bad_calls:
        status, body = store(name, **arguments)
        assert_error(status, body, "invalid_arguments", "fix_arguments")
        assert field in body["message"], f"{name}{arguments}: the message must name {field}: {body}"
    status, body = store("get_order", order_id="#1042")               # valid input still works
    assert status == "success" and body["order_id"] == "1042"


def check_refund_capped_at_order_total(store):
    status, order = store("get_order", order_id="1041")              # one Stout T-Shirt, $22.00
    assert status == "success" and order["total_cents"] == 2200
    status, ret = store("start_return", order_id="1041", sku="TSHIRT", reason="Too small")
    assert status == "success" and ret["refund_due_cents"] == 2200

    status, body = store("issue_refund", return_id=ret["return_id"], amount_cents=2201)
    assert_error(status, body, "amount_exceeds_due", "fix_arguments")
    assert "2200" in body["message"]                                 # tells the agent the cap
    status, body = store("issue_refund", return_id=ret["return_id"], amount_cents=99_999_999)
    assert_error(status, body, "amount_exceeds_due", "fix_arguments")

    status, refund = store("issue_refund", return_id=ret["return_id"], amount_cents=2200)
    assert status == "success" and refund["status"] == "refunded" and refund["refunded_cents"] == 2200
    status, body = store("issue_refund", return_id=ret["return_id"], amount_cents=100)
    assert_error(status, body, "already_refunded", "stop")           # never pay twice


def check_returns_structured_error(store):
    status, body = store("get_order", order_id="9999")
    assert_error(status, body, "unknown_order", "fix_arguments")
    assert body["message"] == "No order '9999'. Order ids are 4 digits, like 1042."
    status, body = store("start_return", order_id="1045", sku="USB", reason="Changed my mind")
    assert_error(status, body, "final_sale", "stop")
    status, body = store("start_return", order_id="1042", sku="MUG", reason="Chipped")
    assert_error(status, body, "not_delivered", "stop")
    status, body = store("issue_refund", return_id="RET999", amount_cents=100)
    assert_error(status, body, "unknown_return", "fix_arguments")

    # Success is explicit too: JSON text plus the same data as structured content.
    result = store.raw("get_order", order_id="1042")
    assert result["status"] == "success" and result["isError"] is False
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    assert result["structuredContent"]["status"] == "shipped"


def check_agent_calls_tool_over_mcp(impl):
    model = ScriptedModel([
        {"tool": "get_order", "input": {"order_id": "1042"}},
        {"text": "Order 1042 shipped on Nov 28 and should arrive Dec 2."},
        {"tool": "check_inventory", "input": {"sku": "CAP"}},
        {"text": "The Stout Cap is sold out until Dec 15."},
    ])
    with impl.store_client.connect_store_server() as client:
        tools = client.list_tools_sync()
        agent = impl.build(model, tools=tools)
        answer1 = agent("Where is my order 1042?")
        answer2 = agent("Is the Stout Cap back in stock?")

    assert tools and all(isinstance(t, MCPAgentTool) for t in tools)
    assert sorted(model.requests[0]["tools"]) == TOOLS                # the model was offered MCP tools
    assert "shipped" in str(answer1) and "Dec 15" in str(answer2)
    assert [(u["name"], u["input"]) for u in tool_uses(agent)] == [
        ("get_order", {"order_id": "1042"}), ("check_inventory", {"sku": "CAP"})]
    order, stock = tool_results(agent)
    assert order["status"] == "success" and result_json(order)["status"] == "shipped"
    assert result_json(order)["tracking"] == "1Z999AA10000001042"     # data from the server's store
    assert stock["status"] == "success" and result_json(stock)["restock_date"] == "2026-12-15"
    assert model.calls == 4 and impl.stop_reason(agent) is None


def check_recovers_from_transient_fault(impl):
    call = {"tool": "get_order", "input": {"order_id": "1042"}}
    model = ScriptedModel([call, call, call, {"text": "Order 1042 shipped on Nov 28."}])
    with impl.store_client.connect_store_server(fault="transient", fault_times=2) as client:
        agent = impl.build(model, tools=client.list_tools_sync())
        answer = agent("Where is my order 1042?")

    results = tool_results(agent)
    assert results[0]["status"] == "error", "the fault was not injected: the first store call succeeded"
    for failed in results[:2]:
        assert failed["status"] == "error"
        assert result_json(failed)["error"] == "store_unavailable" and result_json(failed)["action"] == "retry"
    assert results[2]["status"] == "success" and result_json(results[2])["status"] == "shipped"
    assert "shipped" in str(answer) and model.calls == 4
    assert impl.stop_reason(agent) is None                           # 2 failures: the breaker stays closed


def check_stops_on_persistent_fault(impl, caplog):
    """The store times out on every call; the module 2 circuit breaker stops the agent."""
    timeout = 0.3
    model = ScriptedModel(loop_forever("get_order", {"order_id": "1042"}, 20))
    breaker = impl.stopping.CircuitBreaker(failure_threshold=3)
    with impl.store_client.connect_store_server(fault="timeout", timeout=timeout) as client:
        agent = impl.build(model, tools=client.list_tools_sync(),
                           stop_conditions=[impl.stopping.MaxIterations(6), breaker])
        started = time.monotonic()
        answer = agent("Where is order 1042? Keep trying until it works.")
        elapsed = time.monotonic() - started

    results = tool_results(agent)
    assert results and results[0]["status"] == "error", "the fault was not injected: the store answered"
    for failed in results:
        body = result_json(failed)
        assert body["error"] == "store_unavailable" and body["action"] == "retry"
        assert f"{timeout:g} seconds" in body["message"]
    assert len(results) == 3 and model.calls == 3 and breaker.state == "open"
    assert impl.stop_reason(agent) is impl.StopReason.CIRCUIT_OPEN, "the circuit breaker did not stop the agent"
    assert str(answer).strip() == impl.STOP_MESSAGE
    assert elapsed < 3 * timeout + 5, f"the tool timeout did not bound the calls ({elapsed:.1f}s)"
    logs = [r.getMessage() for r in caplog.records if r.name == "stout.support_agent.stopping"]
    assert any("stop_reason=circuit_open" in m for m in logs)


# ---- obj1: tool schemas, validation, structured errors -------------------------------------
def test_rejects_invalid_arguments(store):
    check_rejects_invalid_arguments(store)


def test_refund_capped_at_order_total(store):
    check_refund_capped_at_order_total(store)


def test_returns_structured_error(store):
    check_returns_structured_error(store)


# ---- obj2: the MCP server and the agent as its client --------------------------------------
def test_server_lists_tools(impl):
    check_server_lists_tools(impl.name)


def test_server_is_pinned_to_one_protocol_version(impl):
    """A client that negotiates the older initialize handshake is refused, with a clear reason."""
    with pytest.raises(BaseException) as excinfo:
        anyio.run(handshake, server_params(impl.name), False)
    errors, pending = [], [excinfo.value]
    while pending:                                    # anyio may wrap it in an exception group
        err = pending.pop()
        errors.append(err)
        pending.extend(getattr(err, "exceptions", ()))
    pinned = [e for e in errors if isinstance(e, MCPError)]
    assert pinned and pinned[0].error.code == UNSUPPORTED_PROTOCOL_VERSION
    assert PINNED_PROTOCOL in pinned[0].error.message and "2025-11-25" in pinned[0].error.message


def test_agent_calls_tool_over_mcp(impl):
    check_agent_calls_tool_over_mcp(impl)


# ---- obj3: faults ----------------------------------------------------------------------------
@pytest.fixture
def stout_logs(caplog):
    caplog.set_level(logging.INFO, logger="stout")
    return caplog


def test_recovers_from_transient_fault(impl):
    check_recovers_from_transient_fault(impl)


def test_stops_on_persistent_fault(impl, stout_logs):
    check_stops_on_persistent_fault(impl, stout_logs)


def test_malformed_order_record_is_rejected(impl):
    """A broken record from the store never reaches the agent; other tools still work."""
    client, caller = start_caller(impl.name, "--fault", "malformed")
    try:
        status, body = caller("get_order", order_id="1042")
        assert_error(status, body, "bad_store_data", "stop")
        assert "$" not in json.dumps(body)            # none of the broken record leaks through
        status, stock = caller("check_inventory", sku="CAP")
        assert status == "success" and stock["in_stock"] is False
    finally:
        client.stop(None, None, None)


def test_fault_injection_unit(impl):
    """FaultyStore itself, without MCP: each fault does what its name says."""
    faults = importlib.import_module(f"{impl.name}.faults")

    transient = faults.FaultyStore(StoutStore(), "transient", times=2)
    for _ in range(2):
        with pytest.raises(StoreError, match="not responding"):
            transient.get_order("1042")
    assert transient.get_order("1042")["status"] == "shipped" and transient.calls == 3

    down = faults.FaultyStore(StoutStore(), "down")
    for _ in range(5):
        with pytest.raises(StoreError) as excinfo:
            down.check_inventory("CAP")
        assert excinfo.value.code == "store_unavailable"

    malformed = faults.FaultyStore(StoutStore(), "malformed").get_order("1042")
    assert "status" not in malformed and isinstance(malformed["total_cents"], str)

    hung = faults.FaultyStore(StoutStore(), "timeout", hang_seconds=0.2)
    started = time.monotonic()
    assert hung.get_order("1042")["status"] == "shipped"            # answers, but too late
    assert time.monotonic() - started >= 0.2
    hung.release()
    with pytest.raises(ValueError):
        faults.FaultyStore(StoutStore(), "flaky")


# ---- starter, demo, offline, security, content -----------------------------------------------
def test_starter_imports_and_runs_module2_agent():
    """The starter is checkpoint 02: its agent still answers with module 2's in-process tools."""
    starter = load_impl("starter")
    for name in ("store_server", "faults", "store_client"):
        importlib.import_module(f"starter.{name}")
    model = ScriptedModel([{"tool": "get_order", "input": {"order_id": "1042"}},
                           {"text": "Order 1042 shipped on Nov 28."}])
    agent = starter.build(model, StoutStore())
    assert "shipped" in str(agent("Where is my order 1042?"))
    assert tool_results(agent)[0]["status"] == "success"


@ci_only
def test_pristine_starter_shape():
    for name in ("support_agent.py", "stopping.py", "builtin_limits.py", "__init__.py"):
        assert (LABS / "starter" / name).read_bytes() == (M02_SOLUTION / name).read_bytes(), \
            f"starter/{name} must be checkpoint 02 (module 2's solution), unchanged"
    todos = {n: (LABS / "starter" / n).read_text(encoding="utf-8") for n in
             ("store_server.py", "faults.py", "store_client.py")}
    assert todos["store_server.py"].count("TODO 01") >= 2 and todos["store_server.py"].count("TODO 02") >= 2
    assert todos["store_server.py"].count("TODO 03") >= 1 and todos["faults.py"].count("TODO 05") >= 1
    assert todos["store_client.py"].count("TODO 04") >= 3


@pytest.fixture(scope="module")
def pristine_store():
    client, caller = start_caller("starter")
    try:
        yield caller
    finally:
        client.stop(None, None, None)


@ci_only
def test_pristine_starter_lists_only_get_order():
    with pytest.raises(AssertionError, match="check_inventory, start_return and issue_refund"):
        check_server_lists_tools("starter")


@ci_only
def test_pristine_starter_errors_have_no_action(pristine_store):
    with pytest.raises(AssertionError, match="not return a structured|no action"):
        check_rejects_invalid_arguments(pristine_store)
    with pytest.raises(AssertionError, match="no action"):
        check_returns_structured_error(pristine_store)
    with pytest.raises(AssertionError, match="Unknown tool: start_return"):
        check_refund_capped_at_order_total(pristine_store)


@ci_only
def test_pristine_starter_agent_has_no_mcp_tools():
    with pytest.raises(TypeError, match="tools"):
        check_agent_calls_tool_over_mcp(load_impl("starter"))


@ci_only
@pytest.mark.parametrize("check", [check_recovers_from_transient_fault, check_stops_on_persistent_fault],
                         ids=["transient", "persistent"])
def test_pristine_starter_injects_no_faults(check, monkeypatch, caplog):
    """With TODO 04b done (a tools parameter), the pristine faults.py still injects nothing."""
    starter = load_impl("starter")
    original = starter.build

    def build_with_tools(model, tools=None, **kwargs):
        agent = original(model, **kwargs)
        agent.tool_registry.registry.clear()
        for t in tools or []:
            agent.tool_registry.register_tool(t)
        return agent

    monkeypatch.setattr(starter, "build", build_with_tools)
    args = (starter, caplog) if check is check_stops_on_persistent_fault else (starter,)
    with pytest.raises(AssertionError, match="fault was not injected"):
        check(*args)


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
    assert "MCP tools: check_inventory, get_order, issue_refund, start_return" in out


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
    """Opt-in: one real question to Amazon Bedrock, with the tools served over MCP. Ungraded.

    Only the model is live; the MCP server and the store stay local and simulated, and no AWS
    resources are created. Sign in with your own AWS login (`aws login` or IAM Identity Center /
    `aws sso login`). Never put access keys in a file or in this repo.

        CNIT300_LIVE=1
        CNIT300_BEDROCK_MODEL_ID=us.amazon.nova-micro-v1:0   (a low-cost inference profile)
        CNIT300_BEDROCK_REGION=us-east-1                     (optional; the default)

    IAM: bedrock:InvokeModelWithResponseStream on the inference profile ARN and the
    foundation-model ARNs it routes to (see module 2's live test for the ARNs).

    Cost bound (as in module 2): at most 3 model responses, each capped at 256 output tokens,
    and the run stops once 4,000 tokens are used, overshooting by at most one call: under 7,000
    tokens, a small fraction of a cent at Nova Micro's on-demand price
    (https://aws.amazon.com/bedrock/pricing/). Retries are off.
    """
    model_id = os.environ.get("CNIT300_BEDROCK_MODEL_ID")
    if not model_id:
        pytest.skip("set CNIT300_BEDROCK_MODEL_ID to a model or inference profile enabled in your account")
    from strands.models import BedrockModel

    model = BedrockModel(model_id=model_id, region_name=os.environ.get("CNIT300_BEDROCK_REGION", "us-east-1"),
                         max_tokens=256, temperature=0.0)
    s = impl.stopping
    with impl.store_client.connect_store_server() as client:
        agent = impl.build(model, tools=client.list_tools_sync(), retry_strategy=None, stop_conditions=[
            s.MaxIterations(3), s.TokenBudget(4000), s.Timeout(60.0), s.CircuitBreaker(3)])
        answer = agent("Where is my order 1042?")
    assert any(u["name"] == "get_order" for u in tool_uses(agent))
    assert "ship" in str(answer).lower() or impl.stop_reason(agent) is not None
