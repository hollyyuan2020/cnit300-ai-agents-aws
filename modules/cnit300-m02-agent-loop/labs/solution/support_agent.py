"""The Stout Store support agent: a Strands Agent with function tools over the store.

It answers "Where is my order?" and "Is the Stout Cap back in stock?" by calling the store's
tools. It runs offline on the simulated store and the simulated model (ScriptedModel), so it
costs nothing. Run the demo from labs/:

    python -m solution.support_agent
"""
from __future__ import annotations

import logging

from strands import Agent, tool

from stout_store import StoreError, StoutStore

from .stopping import StopCondition, default_stopping_conditions, stop_reason

SYSTEM_PROMPT = (
    "You are the Stout Store support agent. Answer order-status and stock questions by calling "
    "the store's tools; never guess an order status or a restock date. If a tool returns an "
    "error, explain it to the customer and ask for what you need. When in doubt, go Stout!"
)


def _store_error_result(err: StoreError) -> dict:
    """A StoreError as a tool result the model can read (status "error"), not a crash."""
    return {"status": "error", "content": [{"json": err.to_dict()}]}


def make_store_tools(store: StoutStore) -> list:
    """Function tools bound to one store instance."""

    @tool
    def get_order(order_id: str) -> dict:
        """Look up a Stout Store order: status, items, total, tracking, and delivery dates.

        Args:
            order_id: The 4-digit order id, like 1042 (a leading # is fine).
        """
        try:
            return store.get_order(order_id)
        except StoreError as err:
            return _store_error_result(err)

    @tool
    def check_inventory(sku: str) -> dict:
        """Check whether a product is in stock, and its restock date if it is sold out.

        Args:
            sku: The product SKU: TSHIRT, MUG, NOTEBOOK, CAP, USB, or HEADPHONES.
        """
        try:
            return store.check_inventory(sku)
        except StoreError as err:
            return _store_error_result(err)

    return [get_order, check_inventory]


def build_support_agent(model, store: StoutStore | None = None,
                        stop_conditions: list[StopCondition] | None = None) -> Agent:
    """One support agent. The Agent keeps the conversation (agent.messages) across turns."""
    store = store or StoutStore()
    if stop_conditions is None:
        stop_conditions = default_stopping_conditions()
    return Agent(model=model, tools=make_store_tools(store), system_prompt=SYSTEM_PROMPT,
                 hooks=list(stop_conditions), callback_handler=None)


def demo() -> None:
    from sim_model import ScriptedModel

    model = ScriptedModel([
        {"tool": "get_order", "input": {"order_id": "1042"}},
        {"text": "Order 1042 shipped on Nov 28 (tracking 1Z999AA10000001042) and should arrive Dec 2."},
        {"tool": "check_inventory", "input": {"sku": "CAP"}},
        {"text": "The Stout Cap is sold out; it is due back in stock on Dec 15."},
    ])
    agent = build_support_agent(model)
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
