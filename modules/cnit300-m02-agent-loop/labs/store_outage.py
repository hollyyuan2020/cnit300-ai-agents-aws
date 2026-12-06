"""Simulate the Stout Store API being down, without touching the shared store.

StoreOutage wraps a StoutStore. While the outage is on, every store call raises
StoreError("store_unavailable", ...), the same kind of error a real API returns when it
times out or answers 503. That is an availability failure: the store is the problem, not the
request. Compare an input error such as "unknown_order", where the store answered fine and
the request was wrong.

    store = StoreOutage(StoutStore())
    store.down = True                    # every call fails until you set it back to False
    store = StoreOutage(StoutStore(), failing_calls={1, 2})   # only calls 1 and 2 fail

This file belongs to module 2 only (it is not one of the shared copies).
"""
from __future__ import annotations

from stout_store import StoreError, StoutStore

UNAVAILABLE = "store_unavailable"


class StoreOutage:
    """A StoutStore that can be switched off. `calls` counts every store call that was attempted."""

    def __init__(self, store: StoutStore | None = None, down: bool = False, failing_calls=()):
        self._store = store or StoutStore()
        self.down = down
        self.failing_calls = set(failing_calls)   # 1-based call numbers that fail
        self.calls = 0

    def __getattr__(self, name: str):
        attr = getattr(self._store, name)
        if not callable(attr):
            return attr

        def call(*args, **kwargs):
            self.calls += 1
            if self.down or self.calls in self.failing_calls:
                raise StoreError(UNAVAILABLE, "The store API is not responding. Try again later.")
            return attr(*args, **kwargs)

        return call
