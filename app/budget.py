"""A request deadline shared by the LLM, its tools, language checks, and voice output."""
import time
from contextlib import contextmanager
from contextvars import ContextVar

_deadline = ContextVar("call_deadline", default=None)


def remaining(cap=12.0):
    deadline = _deadline.get()
    value = cap if deadline is None else min(cap, deadline - time.monotonic())
    if value <= 0.05:
        raise TimeoutError("The call turn deadline was reached")
    return value


@contextmanager
def turn_budget(seconds=40.0):
    current = _deadline.get()
    token = _deadline.set(min(current, time.monotonic()+seconds) if current else time.monotonic()+seconds)
    try:
        yield
    finally:
        _deadline.reset(token)


# Sarvam's self-serve chat limit is 60 requests/minute, shared by both 105B model IDs.
# Space requests rather than discovering the limit halfway through a tool turn.
import threading
_slot_lock = threading.Lock()
_next_sarvam_request = 0.0


def reserve_request(provider):
    global _next_sarvam_request
    if not provider.startswith("sarvam:"):
        return
    with _slot_lock:
        now = time.monotonic()
        delay = max(0.0, _next_sarvam_request-now)
        if delay + .1 >= remaining(10):
            raise TimeoutError("Sarvam request queue exceeds the remaining turn budget")
        _next_sarvam_request = now+delay+1.05
    if delay:
        time.sleep(delay)
