"""Output mode module."""

from __future__ import annotations

from collections.abc import AsyncIterator

from baton.events import (
    EVENT_MESSAGE,
    EVENT_MESSAGE_CHUNK,
    EVENT_MESSAGE_END,
    EVENT_TURN_FINISHED,
    BatonEvent,
    make_event,
)


class MessageAggregator:
    """Message Aggregator."""

    def __init__(self) -> None:
        self._buf: dict | None = None

    def feed(self, event: BatonEvent) -> list[BatonEvent]:
        """Feed."""
        if event.event == EVENT_MESSAGE_CHUNK:
            return self._feed_chunk(event)
        if event.event == EVENT_TURN_FINISHED:
            flushed = self._flush(event)
            return [flushed, event] if flushed is not None else [event]
        if event.event == EVENT_MESSAGE_END:
            flushed = self._flush(event)
            return [flushed] if flushed is not None else []
        if event.event == EVENT_MESSAGE:
            flushed = self._flush(event)
            return [flushed, event] if flushed is not None else [event]
        return [event]

    def _feed_chunk(self, event: BatonEvent) -> list[BatonEvent]:
        data = event.data
        key = (data.get("message_id"), data.get("role"), event.subagent)
        rest: list[BatonEvent] = []
        if self._buf is not None and key != self._buf["key"]:
            flushed = self._flush(event)
            rest = [flushed] if flushed is not None else []
        if self._buf is None:
            self._start(event, key)

        block_index = int(data.get("block_index", 0))
        content = data.get("content")
        block = self._buf["blocks"].get(block_index)
        if block is None:
            block = {"type": _block_type(content), "parts": [], "entries": []}
            self._buf["blocks"][block_index] = block
        if block["type"] == "text" and isinstance(content, dict) and content.get("type") == "text":
            block["parts"].append(str(content.get("text", "")))
        else:
            block["entries"].append(content)
        return rest

    def _start(self, event: BatonEvent, key: tuple) -> None:
        self._buf = {
            "key": key,
            "message_id": event.data.get("message_id"),
            "role": event.data.get("role"),
            "subagent": event.subagent,
            "synthetic": bool(event.data.get("synthetic_message_id")),
            "blocks": {},
        }

    def _flush(self, template: BatonEvent) -> BatonEvent | None:
        """Flush."""
        if self._buf is None:
            return None
        buf = self._buf
        self._buf = None
        content: list = []
        for block_index in sorted(buf["blocks"]):
            block = buf["blocks"][block_index]
            if block["type"] == "text":
                content.append({"type": "text", "text": "".join(block["parts"])})
            else:
                content.extend(block["entries"])
        return make_event(
            EVENT_MESSAGE,
            {
                "message_id": buf["message_id"],
                "role": buf["role"],
                "content": content,
                "synthetic_message_id": buf["synthetic"],
            },
            ctx_session_id=template.session_id,
            provider=template.provider,
            baton_instance=template.baton_instance,
            agent_session_id=template.agent_session_id,
            subagent=buf["subagent"],
        )


async def apply_output_mode(events: AsyncIterator[BatonEvent]) -> AsyncIterator[BatonEvent]:
    """Apply output mode."""
    aggregator = MessageAggregator()
    async for event in events:
        for out in aggregator.feed(event):
            yield out


def _block_type(content: object) -> str:
    if isinstance(content, dict) and isinstance(content.get("type"), str):
        return content["type"]
    return "unknown"
