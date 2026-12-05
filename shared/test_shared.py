"""Tests for the shared simulated store and model that every lab builds on."""
import pytest
from strands import Agent, tool

from shared.sim_model import ScriptedModel, ScriptExhausted, loop_forever
from shared.stout_store import REFUND_APPROVAL_LIMIT_CENTS, StoreError, StoutStore


@pytest.fixture
def store():
    return StoutStore()


def test_order_lookup_totals_and_errors(store):
    o = store.get_order("#1042")
    assert o["status"] == "shipped" and o["total_cents"] == 2 * 1400 + 900
    with pytest.raises(StoreError) as e:
        store.get_order("9999")
    assert e.value.code == "unknown_order"


def test_inventory_shows_restock_date_when_sold_out(store):
    cap = store.check_inventory("cap")
    assert cap["in_stock"] is False and cap["restock_date"] == "2026-12-15"
    assert store.check_inventory("TSHIRT")["in_stock"] is True


@pytest.mark.parametrize("order,sku,code", [
    ("1042", "MUG", "not_delivered"),          # shipped, not delivered
    ("1045", "USB", "final_sale"),
    ("1031", "TSHIRT", "outside_return_window"),
    ("1041", "MUG", "item_not_in_order"),
])
def test_return_rules(store, order, sku, code):
    with pytest.raises(StoreError) as e:
        store.start_return(order, sku, "changed my mind")
    assert e.value.code == code


def test_refund_rules(store):
    ret = store.start_return("1041", "TSHIRT", "too small")
    with pytest.raises(StoreError, match="exceeds"):
        store.issue_refund(ret["return_id"], 2201)
    assert store.issue_refund(ret["return_id"], 2200)["status"] == "refunded"
    with pytest.raises(StoreError) as e:
        store.issue_refund(ret["return_id"], 2200)
    assert e.value.code == "already_refunded"
    big = store.start_return("1043", "HEADPHONES", "battery")
    assert big["refund_due_cents"] > REFUND_APPROVAL_LIMIT_CENTS
    with pytest.raises(StoreError) as e:
        store.issue_refund(big["return_id"], 6500)
    assert e.value.code == "needs_approval"
    assert store.issue_refund(big["return_id"], 6500, approved_by="manager")["approved_by"] == "manager"


def test_each_store_is_independent():
    a, b = StoutStore(), StoutStore()
    a.add_review("MUG", 1, "x")
    assert len(a.get_reviews("MUG")) == len(b.get_reviews("MUG")) + 1


def test_scripted_model_drives_a_real_strands_agent(store):
    @tool
    def get_order(order_id: str) -> dict:
        """Look up a Stout Store order."""
        return store.get_order(order_id)

    model = ScriptedModel([{"tool": "get_order", "input": {"order_id": "1042"}},
                           {"text": "Order 1042 shipped on Nov 28."}])
    agent = Agent(model=model, tools=[get_order], callback_handler=None)
    result = agent("Where is order 1042?")
    assert "shipped" in str(result)
    assert model.calls == 2 and model.requests[0]["tools"] == ["get_order"]
    assert result.metrics.accumulated_usage["totalTokens"] == 2 * 180
    with pytest.raises(ScriptExhausted):
        agent("And another question?")
    assert len(loop_forever("get_order", {"order_id": "1"}, 3)) == 3
