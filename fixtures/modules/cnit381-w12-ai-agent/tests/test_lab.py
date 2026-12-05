"""Executable lab test for the AI network agent.

Runs with no devices and no API key:
- the MCP server's tool logic, with netmiko replaced by a fake connection;
- the real MCP stdio handshake (lists the four tools) when mcp<2 and netmiko are installed;
- the agent loop in network_app.py, with fake MCP, Anthropic, and Streamlit objects;
- the password gate, and that content.md matches the lab files.
"""
import ast, asyncio, importlib.util, pathlib, sys, types
from types import SimpleNamespace as NS
from unittest import mock
import pytest

LABS = pathlib.Path(__file__).resolve().parents[1] / "labs"
SERVER = LABS / "net_mcp_server.py"
APP = LABS / "network_app.py"
TOOLS = {"list_devices", "run_show_command", "configure", "save_config"}


# ---------- helpers ----------
class FakeConn:
    def __init__(self, **kw):
        self.kw, self.calls = kw, []
    def enable(self): self.calls.append(("enable",))
    def send_command(self, cmd, **kw): self.calls.append(("show", cmd)); return f"out:{cmd}"
    def send_config_set(self, lines): self.calls.append(("config", lines)); return "configured"
    def save_config(self): self.calls.append(("save",)); return "saved"
    def disconnect(self): self.calls.append(("disconnect",))


def _fake_modules():
    """Stand-ins for mcp, netmiko, anthropic, and streamlit so the lab files import offline."""
    fastmcp = types.ModuleType("mcp.server.fastmcp")
    class FastMCP:
        def __init__(self, name): self.name, self.tools = name, {}
        def tool(self):
            def deco(fn): self.tools[fn.__name__] = fn; return fn
            return deco
        def run(self, **kw): pass
    fastmcp.FastMCP = FastMCP
    mcp = types.ModuleType("mcp")
    mcp.ClientSession = mcp.StdioServerParameters = mock.MagicMock()
    stdio = types.ModuleType("mcp.client.stdio")
    stdio.stdio_client = mock.MagicMock()
    netmiko = types.ModuleType("netmiko")
    netmiko.ConnectHandler = FakeConn
    anthropic = types.ModuleType("anthropic")
    anthropic.Anthropic = mock.MagicMock()
    st = mock.MagicMock()
    st.session_state = {}
    return {"mcp": mcp, "mcp.server": types.ModuleType("mcp.server"), "mcp.server.fastmcp": fastmcp,
            "mcp.client": types.ModuleType("mcp.client"), "mcp.client.stdio": stdio,
            "netmiko": netmiko, "anthropic": anthropic, "streamlit": st}


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def fakes(monkeypatch):
    mods = _fake_modules()
    for k, v in mods.items():
        monkeypatch.setitem(sys.modules, k, v)
    return mods


@pytest.fixture
def server(fakes):
    return _load(SERVER, "lab_net_mcp_server")


@pytest.fixture
def app(fakes):
    return _load(APP, "lab_network_app")


# ---------- the files ----------
@pytest.mark.parametrize("path", [SERVER, APP])
def test_lab_file_parses(path):
    ast.parse(path.read_text(encoding="utf-8"))


def test_app_uses_current_low_cost_model(app):
    assert app.MODEL == "claude-haiku-5-5"
    assert app.MAX_ROUNDS == 10


# ---------- MCP server tool logic ----------
def test_server_registers_four_tools(server):
    assert set(server.mcp.tools) == TOOLS
    assert server.list_devices() == "R1, R2, SW1"


def test_show_tool_refuses_non_show_and_unknown_devices(server, monkeypatch):
    opened = []
    monkeypatch.setattr(server, "ConnectHandler", lambda **kw: opened.append(kw) or FakeConn(**kw))
    assert server.run_show_command("R1", "configure terminal") == "run_show_command only runs 'show' commands."
    assert server.run_show_command("R9", "show version") == "Unknown device 'R9'."
    assert server.configure("R9", "hostname x") == "Unknown device 'R9'."
    # a 'show' prefix must not smuggle in a second line (netmiko would send both)
    for cmd in ("show clock\nwrite memory", "show clock\rconf t", "show run\n"):
        assert server.run_show_command("R1", cmd) == "run_show_command runs one command at a time."
    assert opened == []          # refused before any SSH session


def test_show_tool_runs_command_on_the_right_host(server, monkeypatch):
    conns = []
    monkeypatch.setattr(server, "ConnectHandler", lambda **kw: conns.append(FakeConn(**kw)) or conns[-1])
    assert server.run_show_command("R2", "show ip int brief") == "out:show ip int brief"
    assert conns[0].kw["host"] == "192.168.100.2" and conns[0].kw["device_type"] == "cisco_ios"
    assert conns[0].calls[-1] == ("disconnect",)


def test_configure_sends_one_line_per_command(server, monkeypatch):
    conns = []
    monkeypatch.setattr(server, "ConnectHandler", lambda **kw: conns.append(FakeConn(**kw)) or conns[-1])
    server.configure("R1", "interface Loopback0\n ip address 10.0.0.1 255.255.255.255")
    assert ("config", ["interface Loopback0", " ip address 10.0.0.1 255.255.255.255"]) in conns[0].calls
    assert server.save_config("R1") == "saved"


def test_real_mcp_handshake_lists_tools():
    """Start net_mcp_server.py over stdio with the real mcp<2 SDK and list its tools."""
    pytest.importorskip("netmiko")
    mcp = pytest.importorskip("mcp")
    from mcp.client.stdio import stdio_client

    async def go():
        params = mcp.StdioServerParameters(command=sys.executable, args=[str(SERVER)])
        async with stdio_client(params) as (r, w):
            async with mcp.ClientSession(r, w) as s:
                await s.initialize()
                return {t.name for t in (await s.list_tools()).tools}

    assert asyncio.run(asyncio.wait_for(go(), 60)) == TOOLS


# ---------- the agent loop ----------
class FakeSession:
    def __init__(self, *a): self.called = []
    async def __aenter__(self): return self
    async def __aexit__(self, *a): pass
    async def initialize(self): pass
    async def list_tools(self):
        return NS(tools=[NS(name="configure", description="apply config", inputSchema={"type": "object"})])
    async def call_tool(self, name, args):
        self.called.append((name, args))
        return NS(content=[NS(text=f"{name} ok")])


class FakeStdio:
    def __init__(self, params): pass
    async def __aenter__(self): return ("r", "w")
    async def __aexit__(self, *a): pass


def _wire(app, monkeypatch, responses):
    client = mock.MagicMock()
    client.messages.create.side_effect = responses
    monkeypatch.setattr(app, "Anthropic", lambda: client)
    monkeypatch.setattr(app, "stdio_client", FakeStdio)
    monkeypatch.setattr(app, "ClientSession", FakeSession)
    return client


TOOL_TURN = NS(stop_reason="tool_use", content=[
    NS(type="thinking", thinking="", signature="sig"),
    NS(type="tool_use", id="tu1", name="configure", input={"device": "R2", "config": "interface Loopback22"}),
])
END_TURN = NS(stop_reason="end_turn", content=[
    NS(type="thinking", thinking="", signature="sig2"), NS(type="text", text="Done: Loopback22 on R2."),
])


def test_agent_runs_tool_then_answers(app, monkeypatch):
    client = _wire(app, monkeypatch, [TOOL_TURN, END_TURN])
    steps, answer = asyncio.run(app.run_agent("give R2 a loopback"))
    assert steps == [("configure", {"device": "R2", "config": "interface Loopback22"}, "configure ok")]
    assert answer == "Done: Loopback22 on R2."
    first, second = (c.kwargs for c in client.messages.create.call_args_list)
    assert first["model"] == "claude-haiku-5-5" and first["max_tokens"] == 16000
    assert first["output_config"] == {"effort": "low"}
    assert first["tools"][0]["name"] == "configure" and "input_schema" in first["tools"][0]
    # the assistant turn goes back unchanged (thinking block included), then the tool result
    assert second["messages"][1] == {"role": "assistant", "content": TOOL_TURN.content}
    assert second["messages"][2]["content"] == [
        {"type": "tool_result", "tool_use_id": "tu1", "content": "configure ok"}]


def test_agent_stops_after_max_rounds(app, monkeypatch):
    client = _wire(app, monkeypatch, [TOOL_TURN] * 20)
    steps, answer = asyncio.run(app.run_agent("loop forever"))
    assert client.messages.create.call_count == 10 and len(steps) == 10
    assert answer == "Stopped after 10 rounds of tool calls."


def test_agent_reports_stop_reason_when_there_is_no_text(app, monkeypatch):
    _wire(app, monkeypatch, [NS(stop_reason="max_tokens", content=[NS(type="thinking", thinking="", signature="s")])])
    assert asyncio.run(app.run_agent("x"))[1] == "(no answer - stop reason: max_tokens)"


# ---------- password gate ----------
def test_password_gate(app, fakes, monkeypatch):
    st = fakes["streamlit"]
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    assert app.password_ok() is False                       # not configured: never open

    monkeypatch.setenv("APP_PASSWORD", "lab-pass")
    st.text_input.return_value = "wrong"
    assert app.password_ok() is False and not st.session_state.get("authed")

    st.text_input.return_value = "lab-pass"
    app.password_ok()
    assert st.session_state["authed"] is True and st.rerun.called
    assert app.password_ok() is True


def test_password_gate_handles_non_ascii(app, fakes, monkeypatch):
    st = fakes["streamlit"]
    monkeypatch.setenv("APP_PASSWORD", "clé-réseau")
    st.text_input.return_value = "café"            # would raise TypeError as str
    assert app.password_ok() is False
    st.text_input.return_value = "clé-réseau"
    app.password_ok()
    assert st.session_state["authed"] is True


def test_ui_only_runs_under_streamlit(fakes):
    """Importing the app must not draw pages; main() runs only as the Streamlit script."""
    _load(APP, "lab_network_app_import_only")
    assert not fakes["streamlit"].set_page_config.called


# ---------- content and secrets ----------
@pytest.mark.parametrize("name", ["net_mcp_server.py", "network_app.py"])
def test_content_md_matches_lab_files(name):
    """content.md embeds the lab code for students; it must not drift from labs/."""
    content = {l.strip() for l in (LABS.parent / "content.md").read_text(encoding="utf-8").splitlines()}
    for line in (LABS / name).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            assert line.strip() in content, f"{name} line missing from content.md: {line!r}"


def test_no_api_key_or_password_in_lab_files():
    for p in list(LABS.iterdir()) + [LABS.parent / "content.md"]:
        if not p.is_file() or p.suffix == ".pyc":
            continue
        text = p.read_text(encoding="utf-8")
        for bad in ("sk-ant-api", "sk-ant-admin", "ANTHROPIC_API_KEY=sk", "APP_PASSWORD=\""):
            assert bad not in text, f"{p.name} contains {bad!r}"
