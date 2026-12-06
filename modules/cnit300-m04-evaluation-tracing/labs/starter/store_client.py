"""Connect to the Stout Store MCP server over stdio with the Strands MCPClient.

    with connect_store_server(fault="transient", fault_times=2) as client:
        agent = build_support_agent(model, tools=client.list_tools_sync())
        agent("Where is my order 1042?")

The client starts the server as a child process and talks to it over stdin/stdout. Leaving the
with-block stops it: the MCP SDK closes the server's stdin, waits up to 2 seconds, then kills the
process tree, so no server is left running.

strands-agents 1.69.0 (.venv/Lib/site-packages/strands/tools/mcp/mcp_client.py): MCPClient
(transport_callable, startup_timeout), start()/stop() through `with`, list_tools_sync(), and
map_mcp_content_to_tool_result_content, which subclasses may override. The connection negotiates
the protocol with mcp's negotiate_auto (strands/tools/mcp/_compat.py, negotiate_session).
mcp 2.3.0 (.venv/Lib/site-packages/mcp/client/stdio.py): stdio_client, StdioServerParameters.
"""
from __future__ import annotations

import json
import pathlib
import sys

from mcp import StdioServerParameters, stdio_client
from strands.tools.mcp import MCPClient

LABS_DIR = pathlib.Path(__file__).resolve().parents[1]     # the server runs from labs/, like the demo


class StoreMCPClient(MCPClient):
    """An MCPClient that hands the agent the server's JSON as {"json": ...} blocks.

    The server sends each result as JSON text. The base MCPClient passes text through as
    {"text": ...}; parsing it keeps the error code machine-readable, so the module 2 circuit
    breaker (is_availability_failure) sees "store_unavailable" just as it did with in-process tools.
    """

    def map_mcp_content_to_tool_result_content(self, content):
        block = super().map_mcp_content_to_tool_result_content(content)
        if block and "text" in block:
            try:
                data = json.loads(block["text"])
            except ValueError:
                return block
            if isinstance(data, dict):
                return {"json": data}
        return block


def server_parameters(fault: str = "none", fault_times: int = 2, timeout: float = 5.0) -> StdioServerParameters:
    """How to start this package's store server (solution or starter) as a child process."""
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", f"{__package__}.store_server", "--fault", fault,
              "--fault-times", str(fault_times), "--timeout", str(timeout)],
        cwd=str(LABS_DIR))


def connect_store_server(fault: str = "none", fault_times: int = 2, timeout: float = 5.0,
                         startup_timeout: int = 30) -> StoreMCPClient:
    """An MCP client for a store server it starts itself. Use it in a with-block."""
    params = server_parameters(fault, fault_times, timeout)
    return StoreMCPClient(lambda: stdio_client(params), startup_timeout=startup_timeout)
