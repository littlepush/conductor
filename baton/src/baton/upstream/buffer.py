"""Buffer module."""

from __future__ import annotations

from collections import deque

DEFAULT_BUFFER_CAP = 10000


class BufferOverflow(Exception):
    """Buffer Overflow."""


class EventBuffer:
    """Event Buffer."""

    def __init__(self, cap: int | None = None) -> None:

        self._items: deque[dict] = deque(maxlen=None)
        self._cap = DEFAULT_BUFFER_CAP if cap is None else cap

    def append(self, frame: dict) -> bool:
        """Append."""
        if len(self._items) >= self._cap:
            return False
        self._items.append(frame)
        return True

    def drop_through(self, event_id: str) -> int:
        """Drop through."""
        released = 0
        while self._items:
            head_id = str(self._items[0].get("event_id", "") or "")
            if not head_id or head_id > event_id:
                break
            self._items.popleft()
            released += 1
        return released

    def snapshot(self) -> list[dict]:
        """Snapshot."""
        return list(self._items)

    def clear(self) -> None:
        """Clear."""
        self._items.clear()

    def __len__(self) -> int:
        return len(self._items)
