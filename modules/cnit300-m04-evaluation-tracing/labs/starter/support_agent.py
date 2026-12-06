"""The Stout Store support agent, now getting its tools from the store's MCP server.

It answers "Where is my order?" and "Is the Stout Cap back in stock?" by calling the store's
tools, and keeps the module 2 stopping conditions (stopping.py). The tools come from the MCP
server (store_server.py) through the Strands MCPClient (store_client.py). It runs offline on the
simulated store and the simulated model (ScriptedModel), so it costs nothing. Run the demo from
labs/:

    python -m solution.support_agent
"""
from __future__ import annotations

import copy
import logging

from strands import Agent, tool
from strands.tools.executors import SequentialToolExecutor

from stout_store import StoreError, StoutStore

from .stopping import StopCondition, default_stopping_conditions, stop_reason

SYSTEM_PROMPT = (
    "You are the Stout Store support agent. Answer order-status and stock questions by calling "
    "the store's tools; never guess an order status or a restock date. If a tool returns an "
    "error, follow its action: retry, fix_arguments (ask the customer for what you need), or "
    "stop (explain, and say a teammate will follow up). When in doubt, go Stout!"
)


# ---- module 2's in-process tools, kept to compare with the MCP tools -----------------------
def _store_result(data: dict) -> dict:
    """Store data as an explicit success tool result (see module 2)."""
    return {"status": "success", "content": [{"json": data}]}


def _store_error_result(err: StoreError) -> dict:
    """A StoreError as an error tool result: a stable `error` code and a curated `message`."""
    return {"status": "error", "content": [{"json": err.to_dict()}]}


def make_store_tools(store: StoutStore) -> list:
    """Module 2's function tools, bound to one store instance in this process."""

    @tool
    def get_order(order_id: str) -> dict:
        """Look up a Stout Store order: status, items, total, tracking, and delivery dates.

        Args:
            order_id: The 4-digit order id, like 1042 (a leading # is fine).
        """
        try:
            return _store_result(store.get_order(order_id))
        except StoreError as err:
            return _store_error_result(err)

    @tool
    def check_inventory(sku: str) -> dict:
        """Check whether a product is in stock, and its restock date if it is sold out.

        Args:
            sku: The product SKU: TSHIRT, MUG, NOTEBOOK, CAP, USB, or HEADPHONES.
        """
        try:
            return _store_result(store.check_inventory(sku))
        except StoreError as err:
            return _store_error_result(err)

    return [get_order, check_inventory]


def build_support_agent(model, store: StoutStore | None = None,
                        stop_conditions: list[StopCondition] | None = None,
                        history: list | None = None, tools: list | None = None,
                        **agent_options) -> Agent:
    """One support agent. The Agent keeps the conversation (agent.messages) across turns.

    tools: the agent's tools. Pass the MCP server's tools, client.list_tools_sync() inside
        `with connect_store_server() as client:` (store_client.py). Without them the agent uses
        module 2's in-process tools over `store`.
    history: a saved conversation (a previous agent.messages) to resume; it is copied.
    agent_options: extra Agent settings (the tests pass retry_strategy).
    """
    if tools is None:
        tools = make_store_tools(store or StoutStore())
    if stop_conditions is None:
        stop_conditions = default_stopping_conditions()
    return Agent(model=model, tools=list(tools), system_prompt=SYSTEM_PROMPT,
                 hooks=list(stop_conditions), callback_handler=None,
                 messages=copy.deepcopy(history) if history else None,
                 # One tool call at a time, in order, so the circuit breaker counts failures
                 # in a row deterministically (see module 2).
                 tool_executor=SequentialToolExecutor(),
                 **agent_options)


def demo() -> None:
    from sim_model import ScriptedModel

    from .store_client import connect_store_server

    model = ScriptedModel([
        {"tool": "get_order", "input": {"order_id": "1042"}},
        {"text": "Order 1042 shipped on Nov 28 (tracking 1Z999AA10000001042) and should arrive Dec 2."},
        {"tool": "check_inventory", "input": {"sku": "CAP"}},
        {"text": "The Stout Cap is sold out; it is due back in stock on Dec 15."},
    ])
    with connect_store_server() as client:              # starts the MCP server; stops it on exit
        tools = client.list_tools_sync()
        print(f"MCP tools: {', '.join(sorted(t.tool_name for t in tools))}")
        agent = build_support_agent(model, tools=tools)
        for question in ["Where is my order 1042?", "Is the Stout Cap back in stock?"]:
            result = agent(question)
            print(f"Customer: {question}")
            print(f"Agent:    {str(result).strip()}")
            print(f"          stop reason: {stop_reason(agent) or 'finished'}")
    usage = agent.event_loop_metrics.accumulated_usage
    print(f"Model calls: {model.calls}   Tokens used: {usage['totalTokens']}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("stout").setLevel(logging.INFO)    # show our stop reasons
    demo()
