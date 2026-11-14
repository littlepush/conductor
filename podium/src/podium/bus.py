"""The in-process distribution bus (design doc §5.2 bus.py / §6.3 slow-consumer self-protection).

Fans frames out to subscribers by scope keys session / turn / server; each
subscriber gets one bounded queue, and on overflow the subscriber's
on_overflow() is called (ws_client uses it to send a slow_consumer error frame
and drop the connection, §8.4); when there are no subscribers, publishing
drops the frame.

The server scope carries list-change notification frames (sessions_changed /
opened_sessions_changed, api.md §7): a client subscribed to it learns about
any session-level change without subscribing to individual sessions.

This module is pure logic (no SQL, no IO) and can be exhaustively unit tested.

Usage examples:
    bus = Bus(maxsize=1000)
    subscriber = MySubscriber()   # needs a queue and an on_overflow()
    bus.subscribe(session_id="cs_x", subscriber=subscriber)
    bus.publish(session_id="cs_x", turn_id="tn_x", frame={"frame": "turn", ...})
    bus.subscribe(server=True, subscriber=subscriber)
    bus.publish_server(frame={"frame": "sessions_changed", ...})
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
    scope: tuple[str, str]  # ("session", sid) | ("turn", tid) | ("server", "")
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
        server: bool = False,
        sub_id: str,
    ) -> str:
        """Subscribe to one scope (server / session / turn, exactly one; giving both session_id and turn_id subscribes to the session scope for the full volume).

        Returns sub_id (the caller echoes it back to the client in the sub_ack frame; unsubscribing uses it for deregistration).
        """
        if server:
            if session_id or turn_id:
                raise ValueError(
                    "a server subscription cannot be combined with session_id / turn_id"
                )
            scope = ("server", "")
        elif session_id:
            scope = ("session", session_id)
        elif turn_id:
            scope = ("turn", turn_id)
        else:  # pragma: no cover — the routing layer already guarantees one of the two
            raise ValueError("subscribe requires session_id or turn_id")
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
        The server scope never receives these frames — it only carries list-change
        notification frames sent via publish_server.
        """
        keys = [("session", session_id)]
        if turn_id is not None:
            keys.append(("turn", turn_id))
        for key in keys:
            for subscriber in self._subs.get(key, []):
                subscriber.enqueue(frame)

    def publish_server(self, *, frame: dict) -> None:
        """Fan out one list-change notification frame to every subscriber of the server scope (api.md §7).

        With no server subscribers the frame is dropped (same as publish); the
        frame carries no payload snapshot — clients refetch on receipt.
        """
        for subscriber in self._subs.get(("server", ""), []):
            subscriber.enqueue(frame)
