"""How many live agent turns may run at once in this process (D11/D13).

The budget gate reads spend that is written only after a turn ends, so every
turn already running passes it; a fixed number of slots is what turns that
window into a bound (at most `chat_max_concurrent_turns` turns past the cap).
It also keeps chat off the worker-thread pool the sync routes share.

Each visitor may hold only a few of them, or one address with several sessions
could keep every slot and shut the rest of the site's visitors out.

Plain counters, not a lock: every caller runs on the event loop thread, and
no method awaits, so check-and-take cannot interleave.
"""

from collections import Counter


class TurnSlots:
    """`visitor` is any stable key for one person; the route uses the budget's
    salted address hash (`traces.hash_ip`), so no raw address is held here."""

    def __init__(self, capacity: int, *, per_visitor: int) -> None:
        self._capacity = capacity
        self._per_visitor = per_visitor
        self._held: Counter[str] = Counter()

    @property
    def in_use(self) -> int:
        return self._held.total()

    @property
    def full(self) -> bool:
        return self.in_use >= self._capacity

    def at_limit(self, visitor: str) -> bool:
        return self._held[visitor] >= self._per_visitor

    def try_acquire(self, visitor: str) -> bool:
        if self.full or self.at_limit(visitor):
            return False
        self._held[visitor] += 1
        return True

    def release(self, visitor: str) -> None:
        if self._held[visitor] == 0:
            raise RuntimeError("TurnSlots.release() without a matching acquire")
        self._held[visitor] -= 1
        if self._held[visitor] == 0:
            del self._held[visitor]
