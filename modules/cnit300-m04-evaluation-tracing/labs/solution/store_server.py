"""The Stout Store's tools as an MCP server: get_order, check_inventory, start_return, issue_refund.

Every tool is built to be hard to misuse:
  - typed, validated parameters: the input schema the agent sees, enforced before the tool runs;
  - an explicit result: the store's data, or a structured error that says what to do next,
        {"error": <the store's code>, "message": <text>, "action": "retry" | "fix_arguments" | "stop"}
  - a per-call timeout, so a hung store API cannot hang the agent.

Run from labs/ (an MCP client normally starts the server for you, over stdio):
    python -m solution.store_server                                   a healthy store
    python -m solution.store_server --fault transient --fault-times 2
    python -m solution.store_server --fault timeout --timeout 0.5

mcp 2.3.0 (read in .venv/Lib/site-packages/mcp): MCPServer and MCPServer.tool() in
server/mcpserver/server.py; arguments are validated against the signature in
server/mcpserver/tools/base.py (Tool.run raises ToolError from a pydantic ValidationError); a
returned CallToolResult is sent as is (server/mcpserver/utilities/func_metadata.py, convert_result);
ServerMiddleware in server/context.py; protocol versions in mcp_types/version.py.
"""
from __future__ import annotations

import argparse
import functools
import json
import os
from typing import Annotated, Any, Literal

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.exceptions import MCPError
from mcp.types import UNSUPPORTED_PROTOCOL_VERSION, CallToolResult, TextContent
from mcp.types.version import MODERN_PROTOCOL_VERSIONS
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from stout_store import StoreError, StoutStore

from .faults import FAULTS, FaultyStore

# The MCP spec revision this server speaks. mcp 2.3.0 serves the 2025-11-25 handshake and the
# stateless 2026-07-28 revision on one connection; the Strands MCPClient negotiates 2026-07-28
# (server/discover). Pinning it means a client on another revision gets a clear error.
PROTOCOL_VERSION = "2026-07-28"
assert PROTOCOL_VERSION in MODERN_PROTOCOL_VERSIONS, "the installed mcp SDK no longer speaks the pinned version"

DEFAULT_TIMEOUT_SECONDS = 5.0

# ---- 01 typed parameters: the schema the agent sees ----------------------------------------
OrderId = Annotated[str, Field(pattern=r"^#?[0-9]{4}$",
                               description="The 4-digit order id, like 1042 (a leading # is fine).")]
Sku = Literal["TSHIRT", "MUG", "NOTEBOOK", "CAP", "USB", "HEADPHONES"]
ReturnId = Annotated[str, Field(pattern=r"^RET[0-9]{3}$", description="The id start_return gave, like RET001.")]
Cents = Annotated[int, Field(gt=0, strict=True, description="Whole cents, like 1400 for $14.00.")]
Reason = Annotated[str, Field(min_length=1, max_length=200, description="Why the customer is returning it.")]


class OrderRecord(BaseModel):
    """What a get_order answer must look like before the agent may see it."""
    model_config = ConfigDict(strict=True, extra="allow")
    order_id: str
    status: Literal["placed", "shipped", "delivered", "returned"]
    total_cents: int
    items: list[dict]


# ---- 02 structured errors: tell the agent what to do next ----------------------------------
ACTIONS = {
    "store_unavailable": "retry",            # the store failed or was too slow; it may work next time
    "invalid_arguments": "fix_arguments",    # the call did not match the tool's schema
    "unknown_order": "fix_arguments",
    "unknown_product": "fix_arguments",
    "unknown_return": "fix_arguments",
    "item_not_in_order": "fix_arguments",
    "invalid_amount": "fix_arguments",
    "amount_exceeds_due": "fix_arguments",   # the refund cap: ask for no more than is due
}   # anything else (final_sale, needs_approval, bad_store_data, ...) is "stop": do not call again


def ok_result(data: Any) -> CallToolResult:
    """Store data as an explicit success result: JSON text plus the same data as structured content."""
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(data))], structured_content=data)


def error_result(code: str, message: str) -> CallToolResult:
    """A structured error the agent can act on, marked is_error."""
    body = {"error": code, "message": message, "action": ACTIONS.get(code, "stop")}
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(body))],
                          structured_content=body, is_error=True)


def describe(err: ValidationError) -> str:
    """Which arguments were wrong and why. The rejected values stay out: they are the caller's data."""
    return "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in err.errors())


class StoreServer(MCPServer):
    """An MCPServer whose argument errors are structured like every other tool error.

    MCPServer validates arguments against the tool's signature and, if they do not match,
    raises ToolError from the pydantic ValidationError; by default that reaches the client as
    plain text. call_tool is the public entry point for every tool call, so we convert it here.
    """

    async def call_tool(self, name: str, arguments: dict[str, Any], context=None):
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            if isinstance(exc.__cause__, ValidationError):
                return error_result("invalid_arguments", describe(exc.__cause__))
            raise


async def pin_protocol_version(ctx, call_next):
    """Serve tools only to clients that negotiated PROTOCOL_VERSION."""
    if ctx.method.startswith("tools/") and ctx.protocol_version != PROTOCOL_VERSION:
        raise MCPError(code=UNSUPPORTED_PROTOCOL_VERSION,
                       message=f"This server is pinned to MCP {PROTOCOL_VERSION}; "
                               f"the client negotiated {ctx.protocol_version}.",
                       data={"supported": [PROTOCOL_VERSION]})
    return await call_next(ctx)


def build_server(store=None, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> StoreServer:
    """The store server with its four tools, bound to one store (healthy or faulty)."""
    store = store or StoutStore()
    server = StoreServer("stout-store", version="0.1.0", log_level="WARNING",
                         instructions="Stout Store support tools. Money is in integer cents.",
                         middleware=[pin_protocol_version])

    # ---- 03 timeouts: never wait on the store for more than `timeout` seconds ---------------
    async def call_store(method, *args, record: type[BaseModel] | None = None) -> CallToolResult:
        try:
            with anyio.fail_after(timeout):
                # The store client blocks, so it runs in a worker thread. If the deadline passes,
                # the thread is abandoned and the agent gets an answer now.
                data = await anyio.to_thread.run_sync(functools.partial(method, *args),
                                                      abandon_on_cancel=True)
        except TimeoutError:
            return error_result("store_unavailable",
                                f"The store did not answer within {timeout:g} seconds. Try again shortly.")
        except StoreError as err:
            return error_result(err.code, err.message)
        if record is not None:
            try:
                record.model_validate(data)
            except ValidationError:
                return error_result("bad_store_data", "The store sent a record this tool cannot read. "
                                    "Do not retry; a Stout Store teammate must check it.")
        return ok_result(data)

    @server.tool()
    async def get_order(order_id: OrderId) -> CallToolResult:
        """Look up a Stout Store order: status, items, total in cents, tracking, and delivery dates."""
        return await call_store(store.get_order, order_id, record=OrderRecord)

    @server.tool()
    async def check_inventory(sku: Sku) -> CallToolResult:
        """Check whether a product is in stock, and its restock date if it is sold out."""
        return await call_store(store.check_inventory, sku)

    @server.tool()
    async def start_return(order_id: OrderId, sku: Sku, reason: Reason) -> CallToolResult:
        """Open a return for one item of a delivered order. Gives a return_id and the refund due in cents."""
        return await call_store(store.start_return, order_id, sku, reason)

    @server.tool()
    async def issue_refund(return_id: ReturnId, amount_cents: Cents) -> CallToolResult:
        """Refund a return. amount_cents can never exceed the refund due that start_return reported."""
        return await call_store(store.issue_refund, return_id, amount_cents)

    return server


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="The Stout Store MCP server (stdio).")
    parser.add_argument("--fault", choices=FAULTS, default=os.environ.get("STOUT_FAULT", "none"))
    parser.add_argument("--fault-times", type=int, default=2, help="transient: how many calls fail first")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS, help="seconds per store call")
    args = parser.parse_args(argv)

    store = FaultyStore(StoutStore(), args.fault, times=args.fault_times)
    try:
        build_server(store, timeout=args.timeout).run("stdio")
    finally:
        store.release()            # wake any call the "timeout" fault left hanging


if __name__ == "__main__":
    main()
