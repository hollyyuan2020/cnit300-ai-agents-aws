"""Fault injection: make the Stout Store misbehave the way a real API does during a sale.

FaultyStore wraps a StoutStore and changes how its calls behave:

    FaultyStore(StoutStore(), "none")                  a healthy store
    FaultyStore(StoutStore(), "timeout")               every call hangs (longer than the tool timeout)
    FaultyStore(StoutStore(), "transient", times=2)    the first 2 calls fail, then calls succeed
    FaultyStore(StoutStore(), "down")                  every call fails: a persistent outage
    FaultyStore(StoutStore(), "malformed")             get_order returns a broken order record

The MCP server picks the fault at start-up, so tests and students run the same server healthy or
faulty (stdio_client passes only a few environment variables to the server, so clients pass flags):

    python -m starter.store_server --fault transient --fault-times 2
    python -m starter.store_server --fault timeout --timeout 0.5

Your work in this file (the number matches the handout section):
  TODO 05  make each fault happen inside call() below
"""
from __future__ import annotations

import threading

from stout_store import StoreError, StoutStore

FAULTS = ("none", "timeout", "transient", "down", "malformed")
UNAVAILABLE = "store_unavailable"      # the code the module 2 circuit breaker counts


def break_order_record(order: dict) -> dict:
    """An order record as a buggy API might send it: no status, and the total as text."""
    broken = {k: v for k, v in order.items() if k != "status"}
    broken["total_cents"] = f"${order['total_cents'] / 100:.2f}"
    return broken


class FaultyStore:
    """A StoutStore with one injected fault. `calls` counts every store call that was attempted."""

    def __init__(self, store: StoutStore | None = None, fault: str = "none", times: int = 2,
                 hang_seconds: float = 30.0):
        if fault not in FAULTS:
            raise ValueError(f"unknown fault {fault!r}; choose one of {', '.join(FAULTS)}")
        self._store = store or StoutStore()
        self.fault, self.times, self.hang_seconds = fault, times, hang_seconds
        self.calls = 0
        self._released = threading.Event()

    def release(self) -> None:
        """Wake every hung call at once. The server calls this when it shuts down."""
        self._released.set()

    def __getattr__(self, name: str):
        attr = getattr(self._store, name)
        if not callable(attr):
            return attr

        def call(*args, **kwargs):
            self.calls += 1
            # TODO 05: inject self.fault before (and, for "malformed", after) the real call:
            #   "timeout"    hang: self._released.wait(self.hang_seconds), then answer (too late)
            #   "down"       raise StoreError(UNAVAILABLE, "The store API is not responding. Try again shortly.")
            #   "transient"  the same error, but only while self.calls <= self.times
            #   "malformed"  for get_order only, return break_order_record(result)
            result = attr(*args, **kwargs)
            return result

        return call
