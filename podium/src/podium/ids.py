"""ID generation (design doc D11).

session id = `cs_` + lowercase ULID; turn id = `tn_` + lowercase ULID;
command id = `cmd_` + lowercase ULID.

An independent implementation of the same ULID spec as baton
(baton/src/baton/events.py): a 48-bit millisecond timestamp + an 80-bit
random number, Crockford Base32 encoded into 26 characters; within one
process the random part increments monotonically within the same millisecond
to guarantee uniqueness. podium does not import the baton package (process
isolation, interaction only through the frozen protocol), so the same
algorithm is implemented independently here.

Usage examples:
    session_id = new_session_id()   # "cs_01jbj0q4wfhp4s8f6pz87jmvy3"
    ts = now_ts()                   # "2026-10-16T08:30:12.345Z"
"""

from __future__ import annotations

import os
import threading
import time
from datetime import UTC, datetime

_CROCKFORD_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_LOCK = threading.Lock()
_ULID_LAST_TIME = 0
_ULID_LAST_RAND = 0


def new_ulid() -> str:
    """Generate a globally unique ULID (26 uppercase characters), monotonically increasing within the process."""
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
        for shift in range(
            125, -1, -5
        ):  # 128 bits -> 26 groups of 5 bits (the top group only takes 3 bits)
            chars.append(_CROCKFORD_ALPHABET[(value >> shift) & 0x1F])
        return "".join(chars)


def new_session_id() -> str:
    """Generate a session id (cs_ + lowercase ULID)."""
    return "cs_" + new_ulid().lower()


def new_turn_id() -> str:
    """Generate a turn id (tn_ + lowercase ULID)."""
    return "tn_" + new_ulid().lower()


def new_command_id() -> str:
    """Generate a downlink command id (cmd_ + lowercase ULID)."""
    return "cmd_" + new_ulid().lower()


def new_subscription_id() -> str:
    """Generate a subscription id (sub_ + lowercase ULID)."""
    return "sub_" + new_ulid().lower()


def new_job_id() -> str:
    """Generate a job id (jb_ + lowercase ULID; the primary key of an orchestration step execution row, design §7)."""
    return "jb_" + new_ulid().lower()


def new_queue_id() -> str:
    """Generate a queued-task id (qu_ + lowercase ULID; the primary key of the queued_tasks table, design §4.2)."""
    return "qu_" + new_ulid().lower()


def new_upload_id() -> str:
    """Generate an upload staging batch id (up_ + lowercase ULID; one per upload request, the staging directory name)."""
    return "up_" + new_ulid().lower()


def new_mcp_server_id() -> str:
    """Generate an MCP server id (mc_ + lowercase ULID; the primary key of the mcp_servers table)."""
    return "mc_" + new_ulid().lower()


def new_skill_id() -> str:
    """Generate a skill id (sk_ + lowercase ULID; the primary key of the skills table and the storage directory name)."""
    return "sk_" + new_ulid().lower()


def new_sync_run_id() -> str:
    """Generate a sync run id (sy_ + lowercase ULID; the primary key of the sync_runs table)."""
    return "sy_" + new_ulid().lower()


def new_custom_skin_id() -> str:
    """Generate a custom skin id (skin_ + lowercase ULID; the primary key of the custom_skins table).

    The prefix is not sk_: it is already taken by the skill id, so the
    self-describing skin_ is used instead (api.md §4.8).
    """
    return "skin_" + new_ulid().lower()


def now_ts() -> str:
    """The current moment, ISO 8601 UTC with milliseconds (same format as the protocol ts field)."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
