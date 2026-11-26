"""Events module."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

PROTOCOL_VERSION = 1


EVENT_SESSION_STARTED = "session_started"
EVENT_TURN_STARTED = "turn_started"
EVENT_MESSAGE_CHUNK = "message_chunk"
EVENT_MESSAGE = "message"
EVENT_MESSAGE_END = "message_end"
EVENT_TOOL_CALL = "tool_call"
EVENT_PLAN = "plan"
EVENT_USAGE = "usage"
EVENT_NOTICE = "notice"
EVENT_HUMAN_REQUEST = "human_request"


EVENT_HUMAN_REQUEST_CLOSED = "human_request_closed"
EVENT_SESSION_TITLE = "session_title"
EVENT_TURN_FINISHED = "turn_finished"
EVENT_SESSION_CLOSED = "session_closed"
EVENT_ERROR = "error"


ACTION_READ_FILE = "read_file"
ACTION_WRITE_FILE = "write_file"
ACTION_EDIT_FILE = "edit_file"
ACTION_DELETE_FILE = "delete_file"
ACTION_MOVE_FILE = "move_file"
ACTION_SEARCH = "search"
ACTION_EXECUTE = "execute"
ACTION_THINK = "think"
ACTION_FETCH = "fetch"
ACTION_SWITCH_MODE = "switch_mode"
ACTION_SPAWN_SUBAGENT = "spawn_subagent"
ACTION_OTHER = "other"

ACTIONS: frozenset[str] = frozenset(
    {
        ACTION_READ_FILE,
        ACTION_WRITE_FILE,
        ACTION_EDIT_FILE,
        ACTION_DELETE_FILE,
        ACTION_MOVE_FILE,
        ACTION_SEARCH,
        ACTION_EXECUTE,
        ACTION_THINK,
        ACTION_FETCH,
        ACTION_SWITCH_MODE,
        ACTION_SPAWN_SUBAGENT,
        ACTION_OTHER,
    }
)


TOOL_STATUS_PENDING = "pending"
TOOL_STATUS_IN_PROGRESS = "in_progress"
TOOL_STATUS_COMPLETED = "completed"
TOOL_STATUS_FAILED = "failed"
TOOL_STATUS_CANCELLED = "cancelled"


FIDELITY_FULL = "full"
FIDELITY_PARTIAL = "partial"
FIDELITY_DEGRADED = "degraded"


_CROCKFORD_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_LOCK = threading.Lock()
_ULID_LAST_TIME = 0
_ULID_LAST_RAND = 0


def new_event_id() -> str:
    """New event id."""
    global _ULID_LAST_TIME, _ULID_LAST_RAND
    with _ULID_LOCK:
        ts = int(time.time() * 1000)
        if ts == _ULID_LAST_TIME:
            _ULID_LAST_RAND = (_ULID_LAST_RAND + 1) & ((1 << 80) - 1)
        else:
            _ULID_LAST_TIME = ts
            _ULID_LAST_RAND = int.from_bytes(os.urandom(10), "big")
        value = (_ULID_LAST_TIME << 80) | _ULID_LAST_RAND
    chars = []
    for shift in range(125, -1, -5):
        chars.append(_CROCKFORD_ALPHABET[(value >> shift) & 0x1F])
    return "".join(chars)


def now_ts() -> str:
    """Now ts."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class BatonEvent:
    """Baton Event."""

    event: str
    data: dict
    baton_instance: str
    session_id: str
    provider: str
    agent_session_id: str | None = None
    subagent: str | None = None
    cmd_id: str | None = None
    event_id: str = field(default_factory=new_event_id)
    ts: str = field(default_factory=now_ts)

    def to_dict(self) -> dict:
        """To dict."""
        return {
            "frame": "event",
            "protocol": PROTOCOL_VERSION,
            "event": self.event,
            "event_id": self.event_id,
            "ts": self.ts,
            "baton_instance": self.baton_instance,
            "session_id": self.session_id,
            "agent_session_id": self.agent_session_id,
            "provider": self.provider,
            "subagent": self.subagent,
            "cmd_id": self.cmd_id,
            "data": self.data,
        }


def make_event(
    event: str,
    data: dict,
    ctx_session_id: str,
    provider: str,
    baton_instance: str,
    agent_session_id: str | None = None,
    subagent: str | None = None,
    cmd_id: str | None = None,
) -> BatonEvent:
    """Make event."""
    return BatonEvent(
        event=event,
        data=data,
        baton_instance=baton_instance,
        session_id=ctx_session_id,
        provider=provider,
        agent_session_id=agent_session_id,
        subagent=subagent,
        cmd_id=cmd_id,
    )
