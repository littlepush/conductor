"""The in-process distribution bus (design doc §5.2 bus.py / §6.3 slow-consumer self-protection).

Fans frames out to subscribers by the two-level keys session / turn; each
subscriber gets one bounded queue, and on overflow the subscriber's
on_overflow() is called (ws_client uses it to send a slow_consumer error frame
and drop the connection, §8.4); when there are no subscribers, publishing
drops the frame.

This module is pure logic (no SQL, no IO) and can be exhaustively unit tested.

Usage examples:
    bus = Bus(maxsize=1000)
    subscriber = MySubscriber()   # needs a queue and an on_overflow()
    bus.subscribe(session_id="cs_x", subscriber=subscriber)
    bus.publish(session_id="cs_x", turn_id="tn_x", frame={"frame": "turn", ...})
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field


class Subscriber:
    """A subscriber: one bounded receive queue + an overflow callback (the connection layer implements the disconnect semantics)."""

    def __init__(self, maxsize: int, on_overflow) -> None:
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self._on_overflow = on_overflow

    def enqueue(self, frame: dict) -> bool:
        """Enqueue one frame; a full queue triggers the overflow callback and returns False (the publisher never blocks)."""
        try:
            self.queue.put_nowait(frame)
            return True
        except asyncio.QueueFull:
            self._on_overflow()
            return False

    def on_overflow(self) -> None:
        """The overflow callback (no-op by default; the connection layer overrides it with "send a slow_consumer frame, then disconnect")."""


@dataclass
class _Subscription:
    scope: tuple[str, str]  # ("session", sid) | ("turn", tid)
    subscriber: Subscriber
    sub_id: str = field(default="")


class Bus:
    """The in-process fan-out bus: a subscription = (scope, subscriber); publishing matches keys and fans out."""

    def __init__(self, maxsize: int = 1000) -> None:
        self._maxsize = maxsize
        self._subs: dict[tuple[str, str], list[Subscriber]] = {}
        self._by_id: dict[str, tuple[tuple[str, str], Subscriber]] = {}

    def subscribe(
        self,
        *,
        subscriber: Subscriber,
        session_id: str | None = None,
        turn_id: str | None = None,
        sub_id: str,
    ) -> str:
        """Subscribe to one scope (choose one of session or turn; giving both subscribes to the session scope for the full volume).

        Returns sub_id (the caller echoes it back to the client in the sub_ack frame; unsubscribing uses it for deregistration).
        """
        if session_id:
            scope = ("session", session_id)
        elif turn_id:
            scope = ("turn", turn_id)
        else:  # pragma: no cover — the routing layer already guarantees one of the two
            raise ValueError("subscribe 需要 session_id 或 turn_id")
        self._subs.setdefault(scope, []).append(subscriber)
        self._by_id[sub_id] = (scope, subscriber)
        return sub_id

    def unsubscribe(self, sub_id: str) -> None:
        """Unsubscribe by sub_id (idempotent; called for all subscriptions of a connection when it drops)."""
        entry = self._by_id.pop(sub_id, None)
        if entry is None:
            return
        scope, subscriber = entry
        queues = self._subs.get(scope)
        if queues is not None and subscriber in queues:
            queues.remove(subscriber)
            if not queues:
                self._subs.pop(scope, None)

    def unsubscribe_all(self, subscriber: Subscriber) -> None:
        """Deregister all subscriptions of one subscriber (called when the connection drops; idempotent)."""
        for sub_id in [sid for sid, (_, sub) in self._by_id.items() if sub is subscriber]:
            self.unsubscribe(sub_id)

    def publish(self, *, session_id: str, turn_id: str | None = None, frame: dict) -> None:
        """Fan out to the subscribers of both the session and the turn scopes (overflow is left to the subscriber callbacks).

        Without turn_id, only the session scope is fanned out (queue frames belong
        to the session scope: a queued task has no turn_id before it is dequeued).
        """
        keys = [("session", session_id)]
        if turn_id is not None:
            keys.append(("turn", turn_id))
        for key in keys:
            for subscriber in self._subs.get(key, []):
                subscriber.enqueue(frame)
