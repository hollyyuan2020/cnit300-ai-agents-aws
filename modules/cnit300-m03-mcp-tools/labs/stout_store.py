"""Stout Store, simulated: the made-up shop CNIT 300's agents work for.

A small, deterministic, in-memory store with the same data model as the live serverless
store: products, customers, orders, returns, product reviews, and policies. Labs and tests
use it offline, with no AWS account and no cost. When in doubt, go Stout!

Every public function returns plain dicts (JSON-ready) or raises StoreError with a code the
agent can act on. Money is in integer cents. "Today" is fixed (TODAY) so results never drift.

This file is shared: the canonical copy is shared/stout_store.py, and each module's labs/
holds an identical copy (validation/test_shared_copies.py checks that they match).
"""
from __future__ import annotations

import copy
import datetime as dt

TODAY = dt.date(2026, 11, 30)          # the store's "today": the Monday after Black Friday
RETURN_WINDOW_DAYS = 30
REFUND_APPROVAL_LIMIT_CENTS = 5000     # refunds above $50 need a manager (module 9)


class StoreError(Exception):
    """A business rule said no. `code` is stable; `message` is for people and agents."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message

    def to_dict(self) -> dict:
        return {"error": self.code, "message": self.message}


_SEED = {
    "products": {
        "TSHIRT": {"sku": "TSHIRT", "name": "Stout T-Shirt", "price_cents": 2200, "inventory": 41,
                   "returnable": True, "notes": "Unworn, with tags, within 30 days."},
        "MUG": {"sku": "MUG", "name": "Blue Devil Mug", "price_cents": 1400, "inventory": 0,
                "restock_date": "2026-12-08", "returnable": True, "notes": "Dishwasher safe."},
        "NOTEBOOK": {"sku": "NOTEBOOK", "name": "Cloud Lab Notebook", "price_cents": 900,
                     "inventory": 120, "returnable": True, "notes": "Graph paper, 120 pages."},
        "CAP": {"sku": "CAP", "name": "Stout Cap", "price_cents": 1800, "inventory": 0,
                "restock_date": "2026-12-15", "returnable": True, "notes": "Adjustable strap."},
        "USB": {"sku": "USB", "name": "Stout USB Drive 64 GB", "price_cents": 1600, "inventory": 15,
                "returnable": False, "notes": "Final sale: electronics cannot be returned once opened."},
        "HEADPHONES": {"sku": "HEADPHONES", "name": "Stout Headphones", "price_cents": 6500,
                       "inventory": 6, "returnable": True, "notes": "Wireless; 1-year warranty."},
    },
    "customers": {
        "C100": {"customer_id": "C100", "name": "Avery Kim", "email": "avery.kim@example.com"},
        "C101": {"customer_id": "C101", "name": "Jordan Lee", "email": "jordan.lee@example.com"},
        "C102": {"customer_id": "C102", "name": "Sam Patel", "email": "sam.patel@example.com"},
        "C103": {"customer_id": "C103", "name": "Riley Chen", "email": "riley.chen@example.com"},
    },
    "orders": {
        "1041": {"order_id": "1041", "customer_id": "C100", "placed": "2026-11-02",
                 "items": [{"sku": "TSHIRT", "qty": 1, "price_cents": 2200}],
                 "status": "delivered", "delivered": "2026-11-06", "tracking": "1Z999AA10000001041"},
        "1042": {"order_id": "1042", "customer_id": "C101", "placed": "2026-11-27",
                 "items": [{"sku": "MUG", "qty": 2, "price_cents": 1400},
                           {"sku": "NOTEBOOK", "qty": 1, "price_cents": 900}],
                 "status": "shipped", "shipped": "2026-11-28", "tracking": "1Z999AA10000001042",
                 "expected_delivery": "2026-12-02"},
        "1043": {"order_id": "1043", "customer_id": "C102", "placed": "2026-11-28",
                 "items": [{"sku": "HEADPHONES", "qty": 1, "price_cents": 6500}],
                 "status": "delivered", "delivered": "2026-11-29", "tracking": "1Z999AA10000001043"},
        "1044": {"order_id": "1044", "customer_id": "C100", "placed": "2026-11-29",
                 "items": [{"sku": "CAP", "qty": 1, "price_cents": 1800}],
                 "status": "placed"},
        "1031": {"order_id": "1031", "customer_id": "C103", "placed": "2026-09-20",
                 "items": [{"sku": "TSHIRT", "qty": 2, "price_cents": 2200}],
                 "status": "delivered", "delivered": "2026-09-24", "tracking": "1Z999AA10000001031"},
        "1045": {"order_id": "1045", "customer_id": "C103", "placed": "2026-11-25",
                 "items": [{"sku": "USB", "qty": 1, "price_cents": 1600}],
                 "status": "delivered", "delivered": "2026-11-28", "tracking": "1Z999AA10000001045"},
    },
    "returns": {},
    "reviews": {
        "MUG": [
            {"review_id": "R1", "rating": 5, "text": "Keeps my coffee warm through a whole lab. Go Stout!"},
            {"review_id": "R2", "rating": 4, "text": "Great mug. The blue is a little darker than the photo."},
        ],
        "TSHIRT": [
            {"review_id": "R3", "rating": 5, "text": "Soft, true to size, survived ten washes."},
        ],
        "HEADPHONES": [
            {"review_id": "R4", "rating": 3, "text": "Good sound; the battery lasts about 15 hours, not 20."},
        ],
    },
    "health": {"status": "ok", "checked": "2026-11-30T09:00:00Z", "alerts": []},
}

POLICIES = {
    "returns": (
        "Stout Store return policy. Items can be returned within 30 days of delivery if they are "
        "unworn and unused, with tags attached. Opened electronics (the Stout USB Drive) are final "
        "sale. Refunds go to the original payment method for the item price; shipping is not "
        "refunded. Refunds over $50.00 are reviewed by a manager before they are issued."
    ),
    "shipping": (
        "Orders ship within 1 business day. Standard delivery takes 3 to 5 business days. Every "
        "shipped order has a tracking number."
    ),
    "faq": (
        "Is the Blue Devil Mug dishwasher safe? Yes. Do you restock sold-out items? Yes; the "
        "product page shows the restock date. Can I change an order? Only before it ships."
    ),
}


class StoutStore:
    """One store instance. Create a fresh one per test or per lab run."""

    def __init__(self):
        self._d = copy.deepcopy(_SEED)
        self._next_return = 1

    # ---- products and inventory -------------------------------------------------------
    def search_products(self, query: str = "") -> list[dict]:
        q = query.strip().lower()
        return [copy.deepcopy(p) for p in self._d["products"].values()
                if not q or q in p["name"].lower() or q in p["sku"].lower()]

    def get_product(self, sku: str) -> dict:
        p = self._d["products"].get(str(sku).upper())
        if p is None:
            raise StoreError("unknown_product", f"No product with SKU {sku!r}.")
        return copy.deepcopy(p)

    def check_inventory(self, sku: str) -> dict:
        p = self.get_product(sku)
        out = {"sku": p["sku"], "name": p["name"], "in_stock": p["inventory"] > 0,
               "inventory": p["inventory"]}
        if p["inventory"] == 0 and p.get("restock_date"):
            out["restock_date"] = p["restock_date"]
        return out

    # ---- customers and orders -----------------------------------------------------------
    def find_customer(self, email: str) -> dict:
        for c in self._d["customers"].values():
            if c["email"].lower() == str(email).strip().lower():
                return copy.deepcopy(c)
        raise StoreError("unknown_customer", f"No customer with email {email!r}.")

    def get_order(self, order_id: str) -> dict:
        o = self._d["orders"].get(str(order_id).strip().lstrip("#"))
        if o is None:
            raise StoreError("unknown_order", f"No order {order_id!r}. Order ids are 4 digits, like 1042.")
        out = copy.deepcopy(o)
        out["total_cents"] = sum(i["qty"] * i["price_cents"] for i in o["items"])
        return out

    def list_orders(self, email: str) -> list[dict]:
        cid = self.find_customer(email)["customer_id"]
        return [self.get_order(o["order_id"]) for o in self._d["orders"].values() if o["customer_id"] == cid]

    # ---- returns and refunds ------------------------------------------------------------
    def start_return(self, order_id: str, sku: str, reason: str) -> dict:
        order = self.get_order(order_id)
        sku = str(sku).upper()
        item = next((i for i in order["items"] if i["sku"] == sku), None)
        if item is None:
            raise StoreError("item_not_in_order", f"Order {order['order_id']} has no {sku}.")
        if order["status"] != "delivered":
            raise StoreError("not_delivered", f"Order {order['order_id']} is {order['status']}; only delivered orders can be returned.")
        product = self.get_product(sku)
        if not product["returnable"]:
            raise StoreError("final_sale", f"{product['name']} is final sale and cannot be returned.")
        age = (TODAY - dt.date.fromisoformat(order["delivered"])).days
        if age > RETURN_WINDOW_DAYS:
            raise StoreError("outside_return_window", f"Delivered {age} days ago; returns are accepted within {RETURN_WINDOW_DAYS} days.")
        rid = f"RET{self._next_return:03d}"
        self._next_return += 1
        ret = {"return_id": rid, "order_id": order["order_id"], "sku": sku, "reason": str(reason)[:200],
               "refund_due_cents": item["price_cents"], "status": "open"}
        self._d["returns"][rid] = ret
        return copy.deepcopy(ret)

    def issue_refund(self, return_id: str, amount_cents: int, approved_by: str | None = None) -> dict:
        ret = self._d["returns"].get(str(return_id))
        if ret is None:
            raise StoreError("unknown_return", f"No return {return_id!r}. Start a return first.")
        if ret["status"] == "refunded":
            raise StoreError("already_refunded", f"Return {return_id} was already refunded.")
        if not isinstance(amount_cents, int) or amount_cents <= 0:
            raise StoreError("invalid_amount", "amount_cents must be a positive whole number of cents.")
        if amount_cents > ret["refund_due_cents"]:
            raise StoreError("amount_exceeds_due", f"Refund {amount_cents} exceeds the {ret['refund_due_cents']} cents due for this return.")
        if amount_cents > REFUND_APPROVAL_LIMIT_CENTS and not approved_by:
            raise StoreError("needs_approval", f"Refunds over {REFUND_APPROVAL_LIMIT_CENTS} cents need a manager's approval.")
        ret.update(status="refunded", refunded_cents=amount_cents, approved_by=approved_by)
        return copy.deepcopy(ret)

    # ---- reviews, policies, health ------------------------------------------------------
    def get_reviews(self, sku: str) -> list[dict]:
        self.get_product(sku)
        return copy.deepcopy(self._d["reviews"].get(str(sku).upper(), []))

    def add_review(self, sku: str, rating: int, text: str) -> dict:
        """Untrusted customer text. The security module plants an injection here."""
        self.get_product(sku)
        reviews = self._d["reviews"].setdefault(str(sku).upper(), [])
        r = {"review_id": f"R{sum(len(v) for v in self._d['reviews'].values()) + 1}",
             "rating": int(rating), "text": str(text)}
        reviews.append(r)
        return copy.deepcopy(r)

    def get_policy(self, topic: str) -> dict:
        t = str(topic).strip().lower()
        if t not in POLICIES:
            raise StoreError("unknown_policy", f"Policies: {', '.join(POLICIES)}.")
        return {"topic": t, "text": POLICIES[t]}

    def store_health(self) -> dict:
        return copy.deepcopy(self._d["health"])

    def set_health(self, status: str, alerts: list[str]) -> None:
        """For outage drills (operations agent, module 5)."""
        self._d["health"].update(status=status, alerts=list(alerts))
