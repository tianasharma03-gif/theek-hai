"""Separate demo for each browser: its own Service and in-memory Store, dropped when idle."""
from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field

from .models import Call
from .service import OPEN_STATES

IDLE_SECONDS = 2 * 60 * 60
MAX_VISITORS = 50


@dataclass
class Visitor:
    id: str
    service: object
    store: object
    last_seen: float = 0.0
    open_calls: int = 0                    # sockets currently running a call for this visitor
    created: float = field(default_factory=time.monotonic)


class Visitors:
    """factory() returns (service, store), already seeded. Single event loop, so no locks."""
    def __init__(self, factory, idle_seconds: float = IDLE_SECONDS, cap: int = MAX_VISITORS, clock=time.monotonic):
        self.factory, self.idle, self.cap, self.clock = factory, idle_seconds, cap, clock
        self._by_id: dict[str, Visitor] = {}

    def __len__(self) -> int:
        return len(self._by_id)

    def all(self) -> list[Visitor]:
        return list(self._by_id.values())

    @staticmethod
    def busy(v: Visitor) -> bool:
        """A visitor with a call in progress is never dropped."""
        if v.open_calls > 0:
            return True
        try:
            return any(c.state in OPEN_STATES for c in v.store.all("call", Call))
        except Exception:
            return True

    def get(self, vid: str | None, touch: bool = True) -> Visitor | None:
        v = self._by_id.get(vid) if vid else None
        if v is not None and touch:
            v.last_seen = self.clock()
        return v

    def is_current(self, v: Visitor) -> bool:
        return self._by_id.get(v.id) is v

    def create(self) -> Visitor | None:
        """New visitor with a fresh random id. None when the cap is reached and everyone is busy."""
        self.expire()
        if len(self._by_id) >= self.cap:
            idle = [x for x in self._by_id.values() if not self.busy(x)]
            if not idle:
                return None
            self._drop(min(idle, key=lambda x: x.last_seen))
        service, store = self.factory()
        v = Visitor(id=secrets.token_urlsafe(24), service=service, store=store, last_seen=self.clock())
        self._by_id[v.id] = v
        return v

    def expire(self) -> int:
        now, n = self.clock(), 0
        for v in list(self._by_id.values()):
            if now - v.last_seen > self.idle and not self.busy(v):
                self._drop(v)
                n += 1
        return n

    def _drop(self, v: Visitor) -> None:
        self._by_id.pop(v.id, None)
        try:
            v.store._db.close()
        except Exception:
            pass
