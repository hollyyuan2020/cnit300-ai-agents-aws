"""The Stout Store support agent: a Strands Agent with function tools over the store.

STARTER: get_order works. Your jobs in this file are marked TODO (section 02 of the handout).
Run the demo from labs/:

    python -m starter.support_agent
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

    # TODO (02): add a second tool, check_inventory(sku: str) -> dict.
    #   - Decorate it with @tool and write a docstring with an Args: section; the model reads it
    #     to decide when to call the tool.
    #   - Return store.check_inventory(sku).
    #   - Catch StoreError and return _store_error_result(err), as get_order does.
    #   - Add it to the list below.

    return [get_order]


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
        # TODO (02): once check_inventory exists, script a second turn:
        #   {"tool": "check_inventory", "input": {"sku": "CAP"}},
        #   {"text": "The Stout Cap is sold out; it is due back in stock on Dec 15."},
    ])
    agent = build_support_agent(model)
    questions = ["Where is my order 1042?"]  # TODO (02): add "Is the Stout Cap back in stock?"
    for question in questions:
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
