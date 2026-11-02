"""The message aggregator (the server-side implementation of the aggregation spec of protocol v1 §5.5, design doc D7 / §6.2).

The spec (the same document as baton/src/baton/output_mode.py, implemented in
a different place):
- the aggregation key = `(message_id, role, subagent)` (the session is constant within a turn, so the key degenerates to a triple);
- within the same message, group by `block_index` and append text of the same block in order;
- close judgment: a new message_id / a role change / an explicit message_end / turn_finished /
  the fallback flush on process exit;
- single buffer (behavior aligned with the baton MessageAggregator): only one message is streaming at any moment,
  a key change closes the old message and opens a new buffer — "the same message_id with a role change" therefore
  produces two message rows (the messages unique index includes role, and the two coexist without overwriting each other);
- `synthetic_message_id` takes the passthrough value of the first chunk (distinguishing a baton-synthesized ID from an agent's own ID);
- non-text blocks (resource_link etc.) are kept as-is in content; text = the concatenation of all text blocks;
- started_at = the ts of the first chunk; ended_at = the ts of the chunk that triggered the close;
  on the fallback flush at process exit, ended_at = None (unclosed, §7.1).

This module is pure logic (no SQL, no IO) and can be exhaustively unit tested.

Usage examples:
    agg = TurnAggregator()
    closed = agg.feed_chunk(message_id="m1", role="assistant", subagent=None,
                            block_index=0, content={"type": "text", "text": "hello"},
                            ts="2026-10-16T08:30:12.345Z", synthetic=False)
    ...
    row = agg.flush(ts=None)  # fallback flush on process exit: the unclosed message is flushed, ended_at=None
"""

from __future__ import annotations

from dataclasses import dataclass, field

# The terminal state set of tool calls (for the ended_at bookkeeping)
TOOL_TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})


@dataclass
class AggregatedMessage:
    """One closed message (the parameter carrier of store.insert_message)."""

    message_id: str
    role: str
    subagent: str | None
    synthetic: bool
    content: list[dict]
    text: str
    started_at: str
    ended_at: str | None

    def to_api(self, *, id: int, turn_id: str, session_id: str, origin: str) -> dict:
        """The aggregated row -> the API/push frame shape (same as a history endpoint entry, §7.2)."""
        return {
            "id": id,
            "turn_id": turn_id,
            "session_id": session_id,
            "message_id": self.message_id,
            "role": self.role,
            "subagent": self.subagent,
            "origin": origin,
            "content": self.content,
            "text": self.text,
            "synthetic_message_id": self.synthetic,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
        }


@dataclass
class _Buffer:
    """The single buffer: one message being streamed and assembled."""

    message_id: str
    role: str
    subagent: str | None
    synthetic: bool
    started_at: str
    blocks: dict[int, dict] = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str, str | None]:
        return (self.message_id, self.role, self.subagent)


def _block_text(blocks: dict[int, dict]) -> tuple[list[dict], str]:
    """Produce the content list and the text concatenation in block_index order."""
    content: list[dict] = []
    for index in sorted(blocks):
        block = blocks[index]
        if block["type"] == "text":
            content.append({"type": "text", "text": "".join(block["parts"])})
        else:
            content.extend(block["entries"])
    text = "".join(
        item.get("text", "")
        for item in content
        if isinstance(item, dict) and item.get("type") == "text"
    )
    return content, text


class TurnAggregator:
    """The aggregator of a single turn: chunks flow in, closed message rows flow out (the store landing is done by the caller)."""

    def __init__(self) -> None:
        self._buf: _Buffer | None = None

    # ---- feeding ----

    def feed_chunk(
        self,
        *,
        message_id: str,
        role: str,
        subagent: str | None,
        block_index: int,
        content: dict,
        ts: str,
        synthetic: bool,
    ) -> AggregatedMessage | None:
        """Feed one message_chunk; returns the closed old message on a key switch (None otherwise)."""
        key = (message_id, role, subagent)
        closed: AggregatedMessage | None = None
        if self._buf is not None and key != self._buf.key:
            closed = self._flush(ts)
        if self._buf is None:
            self._buf = _Buffer(
                message_id=message_id,
                role=role,
                subagent=subagent,
                synthetic=synthetic,
                started_at=ts,
            )
        # The common path: write this chunk into the current buffer (after a switch, this chunk belongs to the new message)
        try:
            index = int(block_index)
        except (TypeError, ValueError):
            index = 0
        if not isinstance(content, dict):
            content = {"type": "unknown", "value": content}
        block = self._buf.blocks.get(index)
        if block is None:
            block = {
                "type": content.get("type") if isinstance(content.get("type"), str) else "unknown",
                "parts": [],
                "entries": [],
            }
            self._buf.blocks[index] = block
        if block["type"] == "text" and content.get("type") == "text":
            block["parts"].append(str(content.get("text", "")))
        else:
            block["entries"].append(content)
        return closed

    def feed_message(
        self,
        *,
        message_id: str,
        role: str,
        subagent: str | None,
        content: list[dict],
        ts: str,
        synthetic: bool,
    ) -> tuple[AggregatedMessage | None, AggregatedMessage]:
        """The message event passes straight through (carrying its own close semantics): flush the current buffer first, then produce the complete message row."""
        closed = self._flush(ts)
        if not isinstance(content, list):
            content = []
        text = "".join(
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        )
        return closed, AggregatedMessage(
            message_id=message_id,
            role=role,
            subagent=subagent,
            synthetic=synthetic,
            content=content,
            text=text,
            started_at=ts,
            ended_at=ts,
        )

    def feed_message_end(self, ts: str) -> AggregatedMessage | None:
        """Explicit close (message_end): produce the current buffer (None when there is no buffer)."""
        return self._flush(ts)

    def flush(self, ts: str | None) -> AggregatedMessage | None:
        """turn_finished / the fallback flush on process exit: ts=None means unclosed (ended_at=None)."""
        return self._flush(ts)

    # ---- internals ----

    def _flush(self, ts: str | None) -> AggregatedMessage | None:
        if self._buf is None:
            return None
        buf = self._buf
        self._buf = None
        content, text = _block_text(buf.blocks)
        return AggregatedMessage(
            message_id=buf.message_id,
            role=buf.role,
            subagent=buf.subagent,
            synthetic=buf.synthetic,
            content=content,
            text=text,
            started_at=buf.started_at,
            ended_at=ts,
        )


def tool_call_row_from_event(
    *, turn_id: str, session_id: str, subagent: str | None, data: dict, ts: str
) -> dict | None:
    """A tool_call event snapshot -> the tool_calls row (overwrite; None when tool_call_id is missing).

    subagent is taken from the outer layer of the event frame (the same
    reading as the message frame; Issue #51): NULL = the main agent.
    """
    tool_call_id = data.get("tool_call_id") or data.get("toolCallId")
    if not isinstance(tool_call_id, str) or not tool_call_id:
        return None
    raw = data.get("raw")
    status = data.get("status")
    return {
        "turn_id": turn_id,
        "tool_call_id": tool_call_id,
        "session_id": session_id,
        "subagent": subagent,
        "title": data.get("title"),
        "name": data.get("name"),
        "kind": data.get("kind"),
        "action": data.get("action"),
        "targets": data.get("targets") or [],
        "status": status if isinstance(status, str) else None,
        "background": bool(data.get("background")),
        "content": data.get("content"),
        "locations": data.get("locations"),
        "raw": raw if isinstance(raw, dict) else None,
        "ts": ts,
        "terminal": status in TOOL_TERMINAL_STATUSES,
    }
