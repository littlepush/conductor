"""The repository layer for runtime reads and writes (design doc §5.2).

Covers all reads and writes needed by the internal channels and the client
APIs: sessions (including the paginated list), turns (row reads/writes,
pagination), messages (the user prompt landing + history), tool calls, events
(deduplicated writes + paging), bindings, the batch state marking of startup
recovery, and the cascade hard deletion of a session. Managed PostgreSQL
runtimes use the same repository through the adapter in postgres_store.py.

Usage examples:
    store = Store(db.connection)
    await store.insert_turn(turn_id=..., session_id=..., provider=..., ...)
    ok = await store.insert_event(event_id=..., ...)  # False = duplicate (deduplicated)
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import json
import sqlite3
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from functools import wraps
from typing import Any, TypeVar

import aiosqlite

from podium.conductor.human_request import (
    WAIT_KIND_AGENT_QUESTION,
    WAIT_KIND_DECLARED,
    first_enum_entry,
)
from podium.conductor.input_protocol import (
    ORIGINAL_REQUIREMENT_ARTIFACT,
    TURN_INPUT_SOURCE_USER,
    original_requirement_declarations,
    validate_startup_paths,
    validate_turn_input_source,
)
from podium.deep_json import dumps_deep, loads_deep
from podium.execution_timing import (
    allocate_execution,
    attach_baton_instance,
    deactivate_execution,
    dump_timing_state,
    finish_instance_wait,
    finish_missing_timing,
    finish_timing,
    finish_tool,
    load_timing_state,
    mark_interrupted,
    start_instance_wait,
    start_tool,
)
from podium.ids import new_ulid, now_ts
from podium.textutil import prompt_summary, text_content
from podium.usage import aggregate_job_usage, summarize_saved_provider_usage

# The non-terminal state set of turns (the scan range of the startup recovery D14)
NONTERMINAL_STATUSES = ("pending", "running")
TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled", "incomplete"})
# The roles whose messages carry agent output blocks (the chunk identity scope)
_CHUNK_IDENTITY_ROLES = ("assistant", "reasoning")


class TemplateWriteError(Exception):
    """A stable template write failure raised inside the storage transaction."""

    def __init__(self, code: str, message: str, *, details: Any = None) -> None:
        self.code = code
        self.message = message
        self.details = details
        super().__init__(message)


def template_content_fingerprint(payload: dict[str, Any]) -> str:
    """Return the stable SHA-256 fingerprint for template write content.

    Example::

        revision = template_content_fingerprint({"body": body, "canvas": None})
    """
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def _json_strict_equal(left: Any, right: Any) -> bool:
    """Compare JSON values without treating integers and floats as identical."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _json_strict_equal(left[key], right[key]) for key in left
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _json_strict_equal(a, b) for a, b in zip(left, right, strict=True)
        )
    return left == right


# The cache_key of the baton version row in metadata_snapshots (Issue #184): every
# single-provider collection upserts the envelope's baton_version here, so the
# assembled full-volume read can restore it without the retired full-volume row.
VERSION_CACHE_KEY = "__version__"

# The updatable column whitelist of the turn table (the hard constraint of update_turn, ruling out unknown columns from dynamic column composition)
TURN_UPDATABLE_COLUMNS = frozenset(
    {
        "status",
        "stop_reason",
        "exit_code",
        "baton_instance",
        "baton_version",
        "agent_session_id",
        "error_code",
        "error_message",
        "started_at",
        "finished_at",
        "duration_ms",
        "usage_json",
        "prompt_summary",
        "open_tool_calls_json",
        "response_text",
    }
)

# The updatable column whitelist of the job table (the hard constraint of update_job, same as update_turn)
JOB_UPDATABLE_COLUMNS = frozenset(
    {
        "status",
        "stop_reason",
        "exit_code",
        "error_code",
        "error_message",
        "baton_instance",
        "baton_version",
        "agent_session_id",
        "started_at",
        "finished_at",
        "duration_ms",
        "usage_json",
        "format_retry_count",
        "prompt_history_json",
        "wait_kind",
        "waiting_request_json",
        "waiting_revision",
        "inputs_json",
        "output_failed",
    }
)

# The record types of job_execution_records (the write entry rejects anything
# else; readers consume what was saved without re-checking). The payload shape
# per type is validated at this single write entry by
# _validate_execution_payload.
EXECUTION_RECORD_TYPES = frozenset(
    {
        "prompt_prepared",
        "prompt_dispatch_attempted",
        "human_requested",
        "human_answered",
        "builtin_completed",
    }
)

# The template step kinds (the jobs.step_type domain written at job creation).
TEMPLATE_STEP_TYPES = frozenset(
    {"agent", "human", "for_each", "loop_count_detector", "sub_template", "auto_reply"}
)

# The built-in step kinds: the engine evaluates them without a provider. A
# builtin_completed record is the computation result of one of these, so its
# step_type field accepts only these three (an agent or human step has no
# engine-side computation to record).
BUILTIN_STEP_TYPES = frozenset({"for_each", "loop_count_detector", "auto_reply"})


def _validate_execution_payload(record_type: str, payload: Any) -> None:
    """Check the payload shape the record type requires (write-entry only; readers consume).

    The shapes follow the design contract: a prepared prompt carries the
    display purpose, the display block copy and the redaction notes; a send
    attempt references the prepared record it tried to deliver; a human
    request carries the phase, the full question, the options and the input
    snapshot; a human answer references its question and carries the phase,
    the chosen value or the free text, and the answer source; a builtin result
    carries the step kind, the actual input parameters and the computed
    output.
    """
    if not isinstance(payload, dict):
        raise ValueError("execution record payload must be a JSON object")
    if record_type == "prompt_prepared":
        if payload.get("purpose") not in ("initial", "format_retry"):
            raise ValueError(
                "prompt_prepared payload needs purpose set to 'initial' or 'format_retry'"
            )
        blocks = payload.get("blocks")
        if not isinstance(blocks, list) or not all(
            isinstance(block, dict) and isinstance(block.get("type"), str) for block in blocks
        ):
            raise ValueError(
                "prompt_prepared payload needs blocks as a list of block objects with a 'type'"
            )
        redactions = payload.get("redactions")
        if not isinstance(redactions, list) or not all(
            isinstance(entry, dict) for entry in redactions
        ):
            raise ValueError("prompt_prepared payload needs redactions as a list of objects")
    elif record_type == "prompt_dispatch_attempted":
        index = payload.get("prepared_record_index")
        if not isinstance(index, int) or isinstance(index, bool) or index < 1:
            raise ValueError(
                "prompt_dispatch_attempted payload needs a positive integer prepared_record_index"
            )
    elif record_type == "human_requested":
        if payload.get("phase") not in ("choice", "input"):
            raise ValueError("human_requested payload needs phase set to 'choice' or 'input'")
        if not isinstance(payload.get("title"), str):
            raise ValueError("human_requested payload needs title as a string")
        options = payload.get("options")
        if not isinstance(options, list) or not all(isinstance(option, str) for option in options):
            raise ValueError("human_requested payload needs options as a list of strings")
        inputs = payload.get("inputs")
        if not isinstance(inputs, list) or not all(
            isinstance(entry, dict) and isinstance(entry.get("name"), str) for entry in inputs
        ):
            raise ValueError(
                "human_requested payload needs inputs as a list of objects with a 'name'"
            )
    elif record_type == "human_answered":
        index = payload.get("request_record_index")
        if not isinstance(index, int) or isinstance(index, bool) or index < 1:
            raise ValueError("human_answered payload needs a positive integer request_record_index")
        if payload.get("phase") not in ("choice", "input"):
            raise ValueError("human_answered payload needs phase set to 'choice' or 'input'")
        if payload.get("source") not in ("user", "default"):
            raise ValueError("human_answered payload needs source set to 'user' or 'default'")
        if not isinstance(payload.get("value"), str) and not isinstance(payload.get("text"), str):
            raise ValueError(
                "human_answered payload needs the chosen 'value' or the free 'text' as a string"
            )
    elif record_type == "builtin_completed":
        if payload.get("step_type") not in BUILTIN_STEP_TYPES:
            raise ValueError(
                "builtin_completed payload needs step_type set to a built-in step kind"
            )
        if not isinstance(payload.get("inputs"), list):
            raise ValueError("builtin_completed payload needs inputs as a list")
        if "output" not in payload:
            raise ValueError("builtin_completed payload needs the computed 'output' field")
        if payload.get("step_type") == "auto_reply":
            _validate_auto_reply_completed_payload(payload)


def _validate_auto_reply_completed_payload(payload: dict[str, Any]) -> None:
    """The fixed record shape of one auto_reply completion (templates.md §4.4.4, api.md §4.2c-1).

    Write-entry only: exactly one input object carrying the declared
    max_reply_count and the verbatim reply text, and exactly the four output
    fields with their types — step_response is a string (the empty string is a
    recorded result), auto_reply a boolean, both counts non-negative integers.
    Readers (the count restore among them) consume what was saved and never
    re-check, so the shape must be complete right here.
    """
    inputs = payload["inputs"]
    if len(inputs) != 1 or not isinstance(inputs[0], dict):
        raise ValueError(
            "auto_reply builtin_completed payload needs inputs as one object"
            " (max_reply_count and auto_reply_content)"
        )
    entry = inputs[0]
    if set(entry) != {"max_reply_count", "auto_reply_content"}:
        raise ValueError(
            "auto_reply inputs only allow the keys max_reply_count and auto_reply_content"
        )
    max_reply_count = entry.get("max_reply_count")
    if (
        isinstance(max_reply_count, bool)
        or not isinstance(max_reply_count, int)
        or max_reply_count < 0
    ):
        raise ValueError("auto_reply inputs need max_reply_count as a non-negative integer")
    if not isinstance(entry.get("auto_reply_content"), str):
        raise ValueError("auto_reply inputs need auto_reply_content as a string")
    output = payload.get("output")
    if not isinstance(output, dict):
        raise ValueError("auto_reply builtin_completed payload needs output as an object")
    if set(output) != {
        "step_response",
        "auto_reply",
        "replied_count_before",
        "replied_count_after",
    }:
        raise ValueError(
            "auto_reply output needs exactly the fields step_response / auto_reply /"
            " replied_count_before / replied_count_after"
        )
    if not isinstance(output.get("step_response"), str):
        raise ValueError("auto_reply output needs step_response as a string")
    if not isinstance(output.get("auto_reply"), bool):
        raise ValueError("auto_reply output needs auto_reply as a boolean")
    for key in ("replied_count_before", "replied_count_after"):
        count = output.get(key)
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError(f"auto_reply output needs {key} as a non-negative integer")


def _parse_iso_ts(value: str) -> datetime:
    """Parse an ISO 8601 timestamp (with the Z suffix) into an aware datetime (for TTL judgments)."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def duration_ms(started_at: str, finished_at: str) -> int:
    """The millisecond difference between two ISO 8601 timestamps (used to backfill turn duration at terminal state, Issue #136)."""
    return int((_parse_iso_ts(finished_at) - _parse_iso_ts(started_at)).total_seconds() * 1000)


def _finish_timing_json(
    *, started_at: str | None, timing_state_json: str | None, finished_at: str
) -> str:
    """Serialize one terminal timing summary from the saved write-time state."""
    if timing_state_json is None:
        summary = finish_missing_timing(started_at=started_at, finished_at=finished_at)
    else:
        if started_at is None:
            summary = finish_missing_timing(started_at=None, finished_at=finished_at)
        else:
            state = load_timing_state(timing_state_json, started_at=started_at)
            summary = finish_timing(state, finished_at=finished_at)
    return json.dumps(summary, ensure_ascii=False, separators=(",", ":"))


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {key: row[index] for index, key in enumerate(row.keys())}


LOCKED_RETRY_ATTEMPTS = 4
LOCKED_RETRY_DELAY_SECONDS = 0.5

_T = TypeVar("_T")


def _is_database_locked(exc: BaseException) -> bool:
    """Whether the exception is SQLite's `database is locked` operational error."""
    return isinstance(exc, sqlite3.OperationalError) and "database is locked" in str(exc)


async def retry_on_database_locked(
    operation: Callable[[], Awaitable[_T]],
    *,
    attempts: int = LOCKED_RETRY_ATTEMPTS,
    delay_seconds: float = LOCKED_RETRY_DELAY_SECONDS,
) -> _T:
    """Run one store operation again while SQLite reports the database as locked.

    SQLite answers a statement with "database is locked" either after the
    busy-handler wait was spent on a genuinely held write lock, or immediately
    when the connection still holds a stale read snapshot (the
    SQLITE_BUSY_SNAPSHOT family, Issue #328). One store operation is safe to
    retry: a single statement commits on its own, and an explicit transaction
    group rolls back completely before its exception escapes, so the retry
    never resumes from the operation's own partial state. Keep the operation
    to a single store call; anything with effects beyond one atomic store
    call must not run through this helper.

    The operation runs at most `attempts` times (the first run included),
    waiting `delay_seconds` between attempts; a non-locked error and the last
    attempt's error are raised unchanged.
    """
    if attempts < 1:
        raise ValueError("attempts counts the first run and must be at least 1")
    attempt = 0
    while True:
        try:
            return await operation()
        except Exception as exc:
            attempt += 1
            if not _is_database_locked(exc) or attempt >= attempts:
                raise
            await asyncio.sleep(delay_seconds)


class LockedRetryStore:
    """A transparent Store wrapper that retries a call while SQLite reports the database as locked.

    The orchestration engine runs hundreds of small store statements per
    turn; one "database is locked" error used to fail the whole turn with
    engine_error (Issue #328). Every Store method is atomic — a single
    autocommit statement, or an explicit transaction group that rolls back
    completely before its exception escapes — so retrying the method call is
    statement-level: nothing around the failed call is redone. Non-callable
    attributes pass through unchanged; only coroutine method calls gain the
    retry.
    """

    def __init__(
        self,
        inner: Store,
        *,
        attempts: int = LOCKED_RETRY_ATTEMPTS,
        delay_seconds: float = LOCKED_RETRY_DELAY_SECONDS,
    ) -> None:
        self._inner = inner
        self._attempts = attempts
        self._delay_seconds = delay_seconds

    def __getattr__(self, name: str) -> Any:
        if name == "_inner":
            # not set yet (never expected outside __init__): stop the lookup
            # here instead of recursing into this handler
            raise AttributeError(name)
        attribute = getattr(self._inner, name)
        if not callable(attribute) or not inspect.iscoroutinefunction(attribute):
            return attribute

        @wraps(attribute)
        async def call(*args: Any, **kwargs: Any) -> Any:
            return await retry_on_database_locked(
                lambda: attribute(*args, **kwargs),
                attempts=self._attempts,
                delay_seconds=self._delay_seconds,
            )

        return call


_TOOL_TERMINAL_STATUSES = ("completed", "failed", "cancelled")


def _fold_event_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fold event rows."""

    tool_first_ts: dict[str, str] = {}
    tool_last_row: dict[str, dict[str, Any]] = {}
    tool_passthrough: set[int] = set()
    usage_keep_seq: set[int] = set()
    prev_usage: tuple[int, Any] | None = None  # (seq, used)

    for row in rows:
        event = row["event"]
        if event == "tool_call":
            data = _event_payload_data(row)
            tool_call_id = data.get("tool_call_id") if isinstance(data, dict) else None
            if not isinstance(tool_call_id, str) or not tool_call_id:
                tool_passthrough.add(row["seq"])
                continue
            if tool_call_id not in tool_first_ts:
                tool_first_ts[tool_call_id] = row["ts"]
            tool_last_row[tool_call_id] = row
        elif event == "usage":
            data = _event_payload_data(row)
            used = data.get("used") if isinstance(data, dict) else None
            if prev_usage is not None and prev_usage[1] == used:
                usage_keep_seq.discard(prev_usage[0])
            usage_keep_seq.add(row["seq"])
            prev_usage = (row["seq"], used)

    out: list[dict[str, Any]] = []
    for row in rows:
        event = row["event"]
        seq = row["seq"]
        if event == "tool_call" and seq not in tool_passthrough:
            tool_call_id = _event_payload_data(row).get("tool_call_id")
            if tool_last_row[tool_call_id]["seq"] != seq:
                continue
            out.append(_folded_tool_call_row(row, tool_first_ts[tool_call_id]))
            continue
        if event == "usage" and seq not in usage_keep_seq:
            continue
        out.append(row)
    return out


def _event_payload_data(row: dict[str, Any]) -> Any:
    """Event payload data."""
    try:
        return json.loads(row["payload_json"]).get("data")
    except (TypeError, ValueError):
        return None


def _folded_tool_call_row(row: dict[str, Any], first_ts: str) -> dict[str, Any]:
    """Folded tool call row."""
    folded = dict(row)
    payload = json.loads(row["payload_json"])
    data = payload.get("data")
    if isinstance(data, dict):
        data = dict(data)
        if not data.get("started_at"):
            data["started_at"] = first_ts
        status = data.get("status")
        if not data.get("ended_at") and status in _TOOL_TERMINAL_STATUSES:
            data["ended_at"] = row["ts"]
        payload["data"] = data
        folded["payload_json"] = json.dumps(payload, ensure_ascii=False)
    return folded


class Store:
    """The SQL read/write collection: holds the aiosqlite connections; every method is a thin SQL wrapper."""

    def __init__(
        self, conn: aiosqlite.Connection, txn_conn: aiosqlite.Connection | None = None
    ) -> None:
        self._conn = conn
        # The dedicated connection of the atomic write groups (_atomic_write):
        # statements there never join a main-connection write and the other way
        # around, so a rollback only touches the group's own statements.
        # Falls back to the main connection when only one was provided (test
        # flows; production wires Database.txn_connection).
        self._txn_conn = txn_conn if txn_conn is not None else conn
        # The serialization lock of explicit transactions (T3: parallel branches finishing evaluations at the same time do not nest BEGIN)
        self._txn_lock = asyncio.Lock()
        # The in-flight flag of an explicit transaction on the MAIN connection
        # (the legacy pattern of the transition audit; skipped by _commit so
        # ordinary writes do not commit the group early). The dedicated
        # transaction connection needs no flag: its transactions are invisible
        # to main-connection commits.
        self._in_explicit_txn = False

    def _managed_operation_filter(self, turn_expression: str = "turn_id") -> str:
        """Limit managed startup recovery to this instance and boot."""

        if not getattr(self._conn, "managed_runtime", False):
            return ""
        return (
            f" AND {turn_expression} IN ("
            "SELECT operation.turn_id FROM podium_runtime.managed_operations AS operation"
            " WHERE operation.enterprise_id=podium_runtime.current_enterprise()"
            " AND operation.instance_id=current_setting('podium.instance_id')::uuid"
            " AND operation.boot_id=current_setting('podium.boot_id')::uuid"
            " AND operation.turn_id IS NOT NULL)"
        )

    async def _commit(self) -> None:
        """Commit (skipped while an explicit transaction on the main connection is in flight — closed by the transaction's own COMMIT)."""
        if self._in_explicit_txn:
            return
        await self._conn.commit()

    async def _fetch_one(
        self, sql: str, params: Sequence[Any] = (), *, conn: aiosqlite.Connection | None = None
    ) -> sqlite3.Row | None:
        """Run one SELECT and take its first row inside a single worker-thread call.

        aiosqlite's Connection.execute_fetchall completes the statement in one
        queue entry of the connection's worker thread: every row is fetched and
        the statement resets, closing the read transaction, before the call
        returns. The async with execute() / fetchone() / close() pattern spans
        several queue entries — a write of another coroutine can queue ahead of
        the statement reset, and when the dedicated transaction connection has
        committed meanwhile, that write sees a stale read snapshot; SQLite then
        answers SQLITE_BUSY ("database is locked") immediately instead of
        waiting through the busy handler (Issue #328). Keeping the whole read
        in one call closes that window; rows are sqlite3.Row because
        Database.connect sets the row factory (Issue #328). conn redirects the
        read to another connection of this database (the transaction-connection
        callers); the main connection is the default.
        """
        rows = await (conn or self._conn).execute_fetchall(sql, params)
        return rows[0] if rows else None

    async def _fetch_all(
        self, sql: str, params: Sequence[Any] = (), *, conn: aiosqlite.Connection | None = None
    ) -> list[sqlite3.Row]:
        """Run one SELECT to completion inside a single worker-thread call (see _fetch_one for why the read must not span worker-thread round trips). conn redirects the read to another connection of this database (the transaction-connection callers); the main connection is the default."""
        return list(await (conn or self._conn).execute_fetchall(sql, params))

    @asynccontextmanager
    async def _atomic_write(self) -> AsyncIterator[aiosqlite.Connection]:
        """Run one group of statements atomically (either all in or all out), isolated from concurrent ordinary writes.

        On the dedicated transaction connection the group runs inside BEGIN
        IMMEDIATE … COMMIT of its own: a main-connection write executes into
        nothing, its commit is never skipped, and a rollback of this group
        cannot revoke it. The record sequence numbers are read inside the
        transaction (after BEGIN), so two concurrent groups cannot take the
        same next index. Without a dedicated connection (tests) the group
        falls back to the main connection under the legacy flag pattern: the
        flag keeps parallel-branch writes from committing the group early.

        Usage examples:
            async with self._atomic_write() as conn:
                await self._insert_execution_record_row(conn=conn, ...)
        """
        dedicated = self._txn_conn is not self._conn
        conn = self._txn_conn
        await self._txn_lock.acquire()
        if not dedicated:
            # Legacy mode: the flag makes ordinary writes of parallel branches
            # skip their commit while this group runs (closed by the group's
            # COMMIT; rollback revokes them with it — accepted there, gone in
            # the dedicated mode). Set only after acquiring the lock: two
            # groups waiting on the same lock each set it for their own
            # window, and the group that leaves cannot clear the flag out
            # from under the group that runs next.
            self._in_explicit_txn = True
        try:
            await conn.execute("BEGIN IMMEDIATE")
        except BaseException:
            if not dedicated:
                self._in_explicit_txn = False
            self._txn_lock.release()
            raise
        try:
            yield conn
            await conn.execute("COMMIT")
        except BaseException:
            with contextlib.suppress(Exception):
                await conn.execute("ROLLBACK")
            raise
        finally:
            self._txn_lock.release()
            if not dedicated:
                self._in_explicit_txn = False

    # ---- sessions ----

    async def session_exists(self, session_id: str) -> bool:
        """Whether the session exists (for the attach validation)."""
        return (
            await self._fetch_one("SELECT 1 FROM sessions WHERE session_id = ?", (session_id,))
            is not None
        )

    async def insert_session(
        self,
        *,
        session_id: str,
        title: str = "",
        default_provider: str | None = None,
        default_workdir: str | None = None,
        default_model: str | None = None,
        created_at: str,
    ) -> None:
        """Insert a session row (for tests and the S2 creation endpoint)."""
        await self._conn.execute(
            "INSERT INTO sessions(session_id, title, default_provider, default_workdir,"
            " default_model, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                title,
                default_provider,
                default_workdir,
                default_model,
                created_at,
                created_at,
            ),
        )
        await self._commit()

    async def insert_session_and_opened_registration(
        self,
        *,
        session_id: str,
        title: str = "",
        default_provider: str | None = None,
        default_workdir: str | None = None,
        default_model: str | None = None,
        created_at: str,
        opened_at: str,
    ) -> None:
        """Insert a session and its initial opened-session record atomically.

        This operation is used when a session is created with its required
        first turn. If either insert fails, neither row is retained.

        Example::

            await store.insert_session_and_opened_registration(
                session_id=session_id,
                created_at=created_at,
                opened_at=created_at,
            )
        """
        async with self._atomic_write() as conn:
            await conn.execute(
                "INSERT INTO sessions(session_id, title, default_provider, default_workdir,"
                " default_model, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    title,
                    default_provider,
                    default_workdir,
                    default_model,
                    created_at,
                    created_at,
                ),
            )
            await conn.execute(
                "INSERT INTO opened_sessions(session_id, opened_at) VALUES (?, ?)",
                (session_id, opened_at),
            )

    async def delete_session_if_empty(self, session_id: str) -> bool:
        """Delete a session and opened-session record only when it has no turn.

        Session creation writes the session before publishing its required
        first turn. If publication fails before the turn insert, this method
        removes both creation records. A session with any turn is preserved
        so a later publication error cannot delete accepted work.
        """
        async with self._atomic_write() as conn:
            await conn.execute(
                "DELETE FROM opened_sessions WHERE session_id = ?"
                " AND NOT EXISTS (SELECT 1 FROM turns WHERE session_id = ?)",
                (session_id, session_id),
            )
            cursor = await conn.execute(
                "DELETE FROM sessions WHERE session_id = ?"
                " AND NOT EXISTS (SELECT 1 FROM turns WHERE session_id = ?)",
                (session_id, session_id),
            )
            return cursor.rowcount > 0

    async def get_session(self, session_id: str) -> dict[str, Any] | None:
        """Take the session row by id (None when absent; for the detail endpoint and the default value fallback)."""
        row = await self._fetch_one("SELECT * FROM sessions WHERE session_id = ?", (session_id,))
        return _row_to_dict(row) if row is not None else None

    async def rename_session(self, session_id: str, title: str) -> bool:
        """Change the session title (manual rename path: title_source is set to 'user').

        Only title / title_source are touched; updated_at is not refreshed.
        The convention of updated_at is "the most recent task activity time",
        with only two refresh points: the turn publish and the turn terminal
        state. Renaming is a metadata change and does not count as task
        activity. Returns whether the row exists (False = the session does not
        exist, for the upper layer to turn into 404).
        """
        cursor = await self._conn.execute(
            "UPDATE sessions SET title = ?, title_source = 'user' WHERE session_id = ?",
            (title, session_id),
        )
        await self._commit()
        return cursor.rowcount > 0

    async def apply_provider_title(self, session_id: str, title: str) -> bool:
        """Apply an agent-side session title (the baton session_title event path).

        Guarded by title_source: a session the user renamed manually
        ('user') keeps the user's title — provider titles never clobber it.
        first_input / default style pushes are filtered by the caller (they
        duplicate our own derivation); here only meaningful titles land, and
        identical titles are a no-op (the resume backfill repeats every turn).
        updated_at is not refreshed (same convention as renaming). Returns
        True when the title actually changed.
        """
        cursor = await self._conn.execute(
            "UPDATE sessions SET title = ?, title_source = 'provider'"
            " WHERE session_id = ? AND title_source != 'user' AND title != ?",
            (title, session_id, title),
        )
        await self._commit()
        return cursor.rowcount > 0

    async def apply_llm_title(self, session_id: str, title: str) -> bool:
        """Apply the LLM title generated at session creation (the podium llm.json path).

        Only overwrites the truncated derived title (title_source='derived'):
        a provider title that arrived first ('provider') or a manual rename
        ('user') wins by the title_source conditions, so this is a no-op in
        both cases; when this lands first, a later provider title still
        overwrites it through apply_provider_title (that statement allows
        overwriting 'llm'). Identical titles are a no-op. updated_at is not
        refreshed (same convention as renaming). Returns True when the title
        actually changed.
        """
        cursor = await self._conn.execute(
            "UPDATE sessions SET title = ?, title_source = 'llm'"
            " WHERE session_id = ? AND title_source = 'derived' AND title != ?",
            (title, session_id, title),
        )
        await self._commit()
        return cursor.rowcount > 0

    async def touch_session_activity(self, session_id: str, ts: str) -> None:
        """Refresh the session's updated_at (unified reading: the most recent task activity time).

        There are only two call timings: the turn publish (pending established)
        and the turn terminal-state write. Metadata changes like renaming are
        not called (no refresh).
        """
        await self._conn.execute(
            "UPDATE sessions SET updated_at = ? WHERE session_id = ?", (ts, session_id)
        )
        await self._commit()

    async def list_sessions(
        self, limit: int, offset: int, query: str | None = None, *, opened_only: bool = False
    ) -> tuple[
        list[
            tuple[
                dict[str, Any],
                dict[str, Any] | None,
                str | None,
                str | None,
                bool,
                str | None,
            ]
        ],
        int,
    ]:
        """The session list (in reverse insertion order), returning (the current page [(session row, the in-flight turn row or None, the latest turn status or None, the latest turn created_at or None, whether the in-flight turn is waiting for a human, the first turn's template name or None)], the total).

        query is the server-side global search (title / session_id substring
        match, case-insensitive for ASCII via SQLite LIKE's default collation):
        it applies to both the page and the total, so pagination stays
        consistent under the filter. None / empty = no filter.

        Each session left-joins at most one in-flight turn (status IN
        pending/running): the D13 publish mutual exclusion lock guarantees at
        most one in-flight turn per session, and the correlated subquery takes
        the latest one by created_at as a defense (when the invariant is
        broken, a session still does not appear repeatedly in the list or break
        the pagination). The latest-turn status and the latest-turn created_at
        are two more correlated subqueries in the same SQL (no per-session
        query, the list stays one round-trip for the whole page): the status
        reads the in-flight turn's status when one is in flight (aligned with
        active_turn), otherwise the last terminal state — the frontend sidebar
        dot reads it as the server-side authority to avoid "a failed turn
        falls back to green"; the created_at is the publish time of the newest
        turn (set when the turn row is created, not refreshed by terminal
        writes) — the frontend sidebar sorts sessions by it as the "last
        activity" key. The first-template name is one more correlated
        subquery in the same SQL (earliest turn by created_at; null when no
        turn carries a template): a template-mode session has no session-level
        provider (the composer locks the provider choice and the create
        request omits it, Issue #115), so the frontend sidebar falls back to
        this name for the meta row's first segment. The waiting flag is true
        when the in-flight turn has a waiting_human step job (a human
        confirmation pause: the turn row stays running during the wait, so the
        status columns alone cannot show it — the frontend sidebar dot needs
        this to tell "waiting for you" from "working"); it is one more batch
        IN query over the page's in-flight turn ids, keeping the list one
        round-trip.
        """

        like_params: tuple[str, ...] = ()
        where_clause = ""
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{escaped}%"
            like_params = (pattern, pattern)
            where_clause = " WHERE s.title LIKE ? ESCAPE '\\' OR s.session_id LIKE ? ESCAPE '\\'"
        join_clause = (
            " JOIN opened_sessions o ON o.session_id = s.session_id" if opened_only else ""
        )
        order_clause = "o.opened_at DESC, s.session_id DESC" if opened_only else "s.rowid DESC"
        total = (
            await self._fetch_one(
                f"SELECT COUNT(*) FROM sessions s{join_clause}{where_clause}", like_params
            )
        )[0]
        fetched = await self._fetch_all(
            "SELECT s.*, ("
            " SELECT t.turn_id FROM turns t"
            " WHERE t.session_id = s.session_id AND t.status IN (?, ?)"
            " ORDER BY t.created_at DESC, t.rowid DESC LIMIT 1"
            ") AS _active_turn_id, ("
            " SELECT t.status FROM turns t"
            " WHERE t.session_id = s.session_id"
            " ORDER BY t.created_at DESC, t.rowid DESC LIMIT 1"
            ") AS _last_turn_status, ("
            " SELECT t.created_at FROM turns t"
            " WHERE t.session_id = s.session_id"
            " ORDER BY t.created_at DESC, t.rowid DESC LIMIT 1"
            ") AS _last_turn_created_at, ("
            " SELECT t.template_name FROM turns t"
            " WHERE t.session_id = s.session_id"
            " ORDER BY t.created_at ASC, t.rowid ASC LIMIT 1"
            ") AS _first_template_name"
            f" FROM sessions s{join_clause}{where_clause}"
            f" ORDER BY {order_clause} LIMIT ? OFFSET ?",
            (*NONTERMINAL_STATUSES, *like_params, limit, offset),
        )
        sessions: list[dict[str, Any]] = []
        active_turn_ids: list[str | None] = []
        last_turn_statuses: list[str | None] = []
        last_turn_created_ats: list[str | None] = []
        first_template_names: list[str | None] = []
        for row in fetched:
            item = _row_to_dict(row)
            active_turn_ids.append(item.pop("_active_turn_id"))
            last_turn_statuses.append(item.pop("_last_turn_status"))
            last_turn_created_ats.append(item.pop("_last_turn_created_at"))
            first_template_names.append(item.pop("_first_template_name"))
            sessions.append(item)
        # Batch-fetch the in-flight turn rows (at most one per session; one IN query fetches the whole current page)
        actives: dict[str, dict[str, Any]] = {}
        wanted = [turn_id for turn_id in active_turn_ids if turn_id is not None]
        if wanted:
            marks = ", ".join("?" * len(wanted))
            for row in await self._fetch_all(
                f"SELECT * FROM turns WHERE turn_id IN ({marks})", wanted
            ):
                turn_row = _row_to_dict(row)
                actives[turn_row["turn_id"]] = turn_row

        waiting_turn_ids: set[str] = set()
        if wanted:
            marks = ", ".join("?" * len(wanted))
            waiting_turn_ids = {
                row[0]
                for row in await self._fetch_all(
                    f"SELECT DISTINCT turn_id FROM jobs WHERE turn_id IN ({marks})"
                    " AND kind = 'step' AND status = 'waiting_human'",
                    wanted,
                )
            }
        pairs = [
            (
                session,
                actives.get(turn_id),
                last_turn_status,
                last_turn_created_at,
                turn_id in waiting_turn_ids,
                first_template_name,
            )
            for session, turn_id, last_turn_status, last_turn_created_at, first_template_name in zip(
                sessions,
                active_turn_ids,
                last_turn_statuses,
                last_turn_created_ats,
                first_template_names,
                strict=True,
            )
        ]
        return pairs, total

    async def get_last_turn_status(self, session_id: str) -> str | None:
        """The status of the session's latest turn (in flight or terminal; None when the session has no turn).

        The detail / rename endpoints share the list's reading so the session
        object keeps one shape everywhere.
        """
        row = await self._fetch_one(
            "SELECT status FROM turns WHERE session_id = ?"
            " ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (session_id,),
        )
        return row[0] if row is not None else None

    async def get_first_template_name(self, session_id: str) -> str | None:
        """The template name of the session's first turn (None when no turn carries a template).

        The detail / rename endpoints share the list's reading so the session
        object keeps one shape everywhere (Issue #115).
        """
        row = await self._fetch_one(
            "SELECT template_name FROM turns WHERE session_id = ?"
            " ORDER BY created_at ASC, rowid ASC LIMIT 1",
            (session_id,),
        )
        return row[0] if row is not None else None

    async def get_last_turn_created_at(self, session_id: str) -> str | None:
        """The created_at of the session's latest turn (publish time only; None when the session has no turn).

        Same reading for the list and the detail: the value is set when the
        turn row is created (user input / orchestration publish) and is NOT
        refreshed by terminal writes — the frontend sidebar sorts sessions by
        it as the "last activity" key, so a finishing turn must not move it.
        """
        row = await self._fetch_one(
            "SELECT created_at FROM turns WHERE session_id = ?"
            " ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (session_id,),
        )
        return row[0] if row is not None else None

    # ---- opened sessions (opened_sessions; the sidebar "opened" list follows the server, 2026-11-04) ----

    async def list_opened_sessions(self) -> list[dict[str, Any]]:
        """The opened-session list in descending open order (newest first; the sidebar order)."""
        return [
            {"session_id": row[0], "opened_at": row[1]}
            for row in await self._fetch_all(
                "SELECT session_id, opened_at FROM opened_sessions ORDER BY opened_at DESC, session_id DESC"
            )
        ]

    async def get_opened_session(self, session_id: str) -> dict[str, Any] | None:
        """One registration of the opened list (None = not in the list)."""
        row = await self._fetch_one(
            "SELECT session_id, opened_at FROM opened_sessions WHERE session_id = ?",
            (session_id,),
        )
        return {"session_id": row[0], "opened_at": row[1]} if row is not None else None

    async def register_opened_session(self, session_id: str, opened_at: str) -> tuple[bool, bool]:
        """Register a session as opened (INSERT OR IGNORE: re-registering keeps the original opened_at, so the list order is only affected by the first open and removals).

        Returns (whether the session exists, whether the INSERT actually took
        effect). exists=False = the session does not exist (for the upper layer
        to turn into 404); inserted=False = it was already registered and this
        call was ignored (the upper layer skips the change notification frame).
        """
        if not await self.session_exists(session_id):
            return False, False
        cursor = await self._conn.execute(
            "INSERT OR IGNORE INTO opened_sessions(session_id, opened_at) VALUES (?, ?)",
            (session_id, opened_at),
        )
        await self._commit()
        return True, cursor.rowcount > 0

    async def remove_opened_session(self, session_id: str) -> bool:
        """Remove a session from the opened list (the sidebar ×; the session itself stays).

        Returns whether the row was present (False = not opened, for the upper
        layer to turn into 404).
        """
        cursor = await self._conn.execute(
            "DELETE FROM opened_sessions WHERE session_id = ?", (session_id,)
        )
        await self._commit()
        return cursor.rowcount > 0

    # ---- last selected (last_selected; the new-session composer selects memory, 2026-11-07) ----

    async def get_last_selected(self) -> dict[str, Any] | None:
        """The recorded new-session creation params (None when never recorded).

        The payload holds the five composer selects of the most recent
        successful POST /api/sessions: provider / agent / thought_level /
        model / template (all nullable). Validity against the current
        providers / templates is checked by the reader (the Web UI), not here.
        """
        row = await self._fetch_one(
            "SELECT payload_json, updated_at FROM last_selected WHERE id = 1"
        )
        if row is None:
            return None
        payload = json.loads(row[0])
        return {**payload, "updated_at": row[1]}

    async def upsert_last_selected(self, payload: dict[str, Any], ts: str) -> None:
        """Record the new-session creation params (single-row upsert: the latest creation wins)."""
        await self._conn.execute(
            "INSERT INTO last_selected(id, payload_json, updated_at) VALUES (1, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET payload_json = excluded.payload_json,"
            " updated_at = excluded.updated_at",
            (json.dumps(payload, ensure_ascii=False), ts),
        )
        await self._commit()

    # ---- custom skins (custom_skins; the Web UI custom-skin library follows the server, api.md §4.8, issue #123) ----

    @staticmethod
    def _custom_skin_row(row: tuple[Any, ...]) -> dict[str, Any]:
        """A custom_skins row -> the api.md §4.8 object shape (colors deserialized from the JSON text)."""
        return {
            "id": row[0],
            "name": row[1],
            "base_skin": row[2],
            "colors": json.loads(row[3]),
            "created_at": row[4],
            "updated_at": row[5],
        }

    async def list_custom_skins(self) -> list[dict[str, Any]]:
        """The custom-skin list in ascending creation order (created first comes first; same millisecond falls back to the id, so the appearance-page card order stays stable)."""
        rows = await self._fetch_all(
            "SELECT id, name, base_skin, colors, created_at, updated_at FROM custom_skins"
            " ORDER BY created_at ASC, id ASC"
        )
        return [self._custom_skin_row(row) for row in rows]

    async def get_custom_skin(self, skin_id: str) -> dict[str, Any] | None:
        """One custom skin (None = the id does not exist)."""
        row = await self._fetch_one(
            "SELECT id, name, base_skin, colors, created_at, updated_at FROM custom_skins"
            " WHERE id = ?",
            (skin_id,),
        )
        return self._custom_skin_row(row) if row is not None else None

    async def custom_skin_name_taken(self, name: str, exclude_id: str | None = None) -> bool:
        """Whether the name is already taken (exact comparison; when exclude_id is given, that skin itself is skipped — used for rename checks)."""
        if exclude_id is None:
            return (
                await self._fetch_one("SELECT 1 FROM custom_skins WHERE name = ?", (name,))
                is not None
            )
        return (
            await self._fetch_one(
                "SELECT 1 FROM custom_skins WHERE name = ? AND id != ?", (name, exclude_id)
            )
            is not None
        )

    async def create_custom_skin(
        self, *, skin_id: str, name: str, base_skin: str | None, colors_json: str, ts: str
    ) -> dict[str, Any]:
        """Insert a custom skin (the caller has already validated name / colors and checked the duplicate name; a concurrent duplicate name is defended by the UNIQUE constraint — the upper layer turns sqlite3.IntegrityError into a 409)."""
        await self._conn.execute(
            "INSERT INTO custom_skins(id, name, base_skin, colors, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (skin_id, name, base_skin, colors_json, ts, ts),
        )
        await self._commit()
        return {
            "id": skin_id,
            "name": name,
            "base_skin": base_skin,
            "colors": json.loads(colors_json),
            "created_at": ts,
            "updated_at": ts,
        }

    async def update_custom_skin(
        self, skin_id: str, fields: dict[str, Any], ts: str
    ) -> dict[str, Any] | None:
        """Update the given keys (a subset of name / base_skin / colors; updated_at is always refreshed).

        Returns the full object after the update (None = the id does not exist,
        for the upper layer to turn into 404).
        """
        if await self._fetch_one("SELECT 1 FROM custom_skins WHERE id = ?", (skin_id,)) is None:
            return None
        assignments = ", ".join(f"{column} = ?" for column in fields)
        parameters = list(fields.values()) + [ts, skin_id]
        await self._conn.execute(
            f"UPDATE custom_skins SET {assignments}, updated_at = ? WHERE id = ?",
            parameters,
        )
        await self._commit()
        return await self.get_custom_skin(skin_id)

    async def delete_custom_skin(self, skin_id: str) -> bool:
        """Delete a custom skin. Returns whether the row was present (False = does not exist, for the upper layer to turn into 404)."""
        cursor = await self._conn.execute("DELETE FROM custom_skins WHERE id = ?", (skin_id,))
        await self._commit()
        return cursor.rowcount > 0

    async def delete_session_cascade(self, session_id: str) -> int:
        """Cascade hard-delete a session (turns / messages / tool calls / events / bindings / queued tasks / opened-session registrations are cleaned together).

        The statistics fields survive: task status, canonical and per-provider
        usage, final timing summaries, and job counts are copied into the
        stats_*_archive tables first. Deleting a session must not remove its
        completed statistics. The caller must already hold the publish lock
        of this session and have confirmed there is no in-flight turn. Returns
        the number of deleted turn rows (0 = the session does not exist, for
        the upper layer to turn into 404).
        """
        async with self._atomic_write() as conn:
            async with conn.execute(
                "SELECT turn_id, created_at, status, provider, usage_json, timing_json"
                " FROM turns WHERE session_id = ? ORDER BY rowid",
                (session_id,),
            ) as cursor:
                turn_rows = [_row_to_dict(row) for row in await cursor.fetchall()]
            async with conn.execute(
                "SELECT * FROM jobs WHERE session_id = ? ORDER BY rowid",
                (session_id,),
            ) as cursor:
                job_rows = [_row_to_dict(row) for row in await cursor.fetchall()]
            jobs_by_turn: dict[str, list[dict[str, Any]]] = {}
            for row in job_rows:
                jobs_by_turn.setdefault(str(row["turn_id"]), []).append(row)

            archived_turn_ids: set[str] = set()
            for turn in turn_rows:
                provider_usage = aggregate_job_usage(
                    jobs_by_turn.get(str(turn["turn_id"]), [])
                ).by_provider
                archive_cursor = await conn.execute(
                    "INSERT INTO stats_turns_archive("
                    "created_at, status, provider, usage_json, turn_id, timing_json,"
                    " provider_usage_json) VALUES (?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(turn_id) WHERE turn_id IS NOT NULL DO NOTHING",
                    (
                        turn["created_at"],
                        turn["status"],
                        turn["provider"],
                        turn["usage_json"],
                        turn["turn_id"],
                        turn["timing_json"],
                        json.dumps(
                            list(provider_usage),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                    ),
                )
                if archive_cursor.rowcount:
                    archived_turn_ids.add(str(turn["turn_id"]))
            archived_jobs = [
                (row["kind"], row["created_at"])
                for row in job_rows
                if str(row["turn_id"]) in archived_turn_ids
            ]
            if archived_jobs:
                await conn.executemany(
                    "INSERT INTO stats_jobs_archive(kind, created_at) VALUES (?, ?)",
                    archived_jobs,
                )
            # job_execution_records has no session_id column, so it must be
            # deleted before this session's job rows are removed.
            await conn.execute(
                "DELETE FROM job_execution_records WHERE job_id IN"
                " (SELECT job_id FROM jobs WHERE session_id = ?)",
                (session_id,),
            )
            for table in ("messages", "events", "jobs", "artifacts", "queued_tasks"):
                await conn.execute(f"DELETE FROM {table} WHERE session_id = ?", (session_id,))
            # These tables have no session_id column. Their turn lookup must
            # run before the turn rows are removed.
            await conn.execute(
                "DELETE FROM job_transitions WHERE turn_id IN"
                " (SELECT turn_id FROM turns WHERE session_id = ?)"
                " OR turn_id NOT IN (SELECT turn_id FROM turns)",
                (session_id,),
            )
            await conn.execute(
                "DELETE FROM turn_startup_paths WHERE turn_id IN"
                " (SELECT turn_id FROM turns WHERE session_id = ?)"
                " OR turn_id NOT IN (SELECT turn_id FROM turns)",
                (session_id,),
            )
            for table in (
                "turns",
                "bindings",
                "conversation_heads",
                "sub_template_histories",
                "sessions",
                "opened_sessions",
            ):
                await conn.execute(f"DELETE FROM {table} WHERE session_id = ?", (session_id,))
        turn_count = len(turn_rows)
        return turn_count

    # ---- queued tasks (queued_tasks; publish requests waiting while the session is busy, design §4.2) ----

    async def insert_queued_task(
        self,
        *,
        queue_id: str,
        session_id: str,
        workdir: str,
        prompt_blocks: list[dict[str, Any]],
        created_at: str,
        provider: str | None = None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        template_name: str | None = None,
        template_json: str | None = None,
        auto_choose_enabled: bool = False,
        input_source: str = TURN_INPUT_SOURCE_USER,
    ) -> None:
        """Insert a queued-task row (before dequeue it is not a turn and produces no messages).

        prompt_blocks stores the user's original input prompt blocks
        (unprocessed content); the three template columns are the snapshot
        frozen at enqueue time (all NULL for simple tasks). One session can
        hold any number of queued rows at the same time (the primary key is
        queue_id, and session_id has no unique constraint).
        """
        validate_turn_input_source(input_source)
        await self._conn.execute(
            "INSERT INTO queued_tasks(queue_id, session_id, provider, agent, thought_level,"
            " model, workdir, prompt_json, template_name, template_json, created_at,"
            " auto_choose_enabled, input_source)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                queue_id,
                session_id,
                provider,
                agent,
                thought_level,
                model,
                workdir,
                json.dumps(prompt_blocks, ensure_ascii=False),
                template_name,
                template_json,
                created_at,
                int(auto_choose_enabled),
                input_source,
            ),
        )
        await self._commit()

    async def get_queued_task(self, queue_id: str) -> dict[str, Any] | None:
        """Take the queued-task row by id (None when absent)."""
        row = await self._fetch_one("SELECT * FROM queued_tasks WHERE queue_id = ?", (queue_id,))
        return _row_to_dict(row) if row is not None else None

    async def list_queued_tasks(self, session_id: str) -> list[dict[str, Any]]:
        """The full list of a session's queued tasks (FIFO: the head first; ORDER BY created_at, rowid).

        rowid serves as the stable ordering basis for multiple enqueues within
        the same millisecond (design §4.2).
        """
        rows = await self._fetch_all(
            "SELECT * FROM queued_tasks WHERE session_id = ? ORDER BY created_at ASC, rowid ASC",
            (session_id,),
        )
        return [_row_to_dict(row) for row in rows]

    async def count_queued_tasks(self, session_id: str) -> int:
        """The number of a session's queued tasks (for the queue-non-empty judgment and the queued_count field)."""
        return (
            await self._fetch_one(
                "SELECT COUNT(*) FROM queued_tasks WHERE session_id = ?", (session_id,)
            )
        )[0]

    async def get_head_queued_task(self, session_id: str) -> dict[str, Any] | None:
        """The head of a session's queue (the dequeue candidate; None when the queue is empty)."""
        row = await self._fetch_one(
            "SELECT * FROM queued_tasks WHERE session_id = ?"
            " ORDER BY created_at ASC, rowid ASC LIMIT 1",
            (session_id,),
        )
        return _row_to_dict(row) if row is not None else None

    async def delete_queued_task(self, queue_id: str) -> bool:
        """Delete the queued-task row (both dequeue and withdrawal delete the row; False when the row does not exist)."""
        cursor = await self._conn.execute(
            "DELETE FROM queued_tasks WHERE queue_id = ?", (queue_id,)
        )
        await self._commit()
        return bool(cursor.rowcount)

    async def delete_unstarted_turn(self, turn_id: str) -> bool:
        """Delete a managed local turn that never started a process."""
        async with self._atomic_write() as conn:
            async with conn.execute(
                "SELECT status,started_at,baton_instance FROM turns WHERE turn_id=?",
                (turn_id,),
            ) as select_cursor:
                raw_row = await select_cursor.fetchone()
                row = _row_to_dict(raw_row) if raw_row is not None else None
            if row is None:
                return False
            if row["started_at"] is not None or row["baton_instance"] is not None:
                raise RuntimeError(f"cannot delete a started turn: {turn_id}")
            await conn.execute(
                "DELETE FROM job_execution_records WHERE job_id IN"
                " (SELECT job_id FROM jobs WHERE turn_id=?)",
                (turn_id,),
            )
            await conn.execute("DELETE FROM messages WHERE turn_id=?", (turn_id,))
            await conn.execute("DELETE FROM events WHERE turn_id=?", (turn_id,))
            await conn.execute("DELETE FROM jobs WHERE turn_id=?", (turn_id,))
            cursor = await conn.execute("DELETE FROM turns WHERE turn_id=?", (turn_id,))
            return bool(cursor.rowcount)

    # ---- turn ----

    async def list_queued_task_sessions(self) -> list[str]:
        """The list of sessions with queued tasks (deduplicated; the scan range of the startup drain, §4.4-3)."""
        return [
            row[0] for row in await self._fetch_all("SELECT DISTINCT session_id FROM queued_tasks")
        ]

    async def _insert_original_requirement_artifact(
        self,
        *,
        conn: aiosqlite.Connection,
        turn_id: str,
        session_id: str,
        source_turn_id: str,
        prompt_blocks: list[dict[str, Any]],
        created_at: str,
    ) -> None:
        """Write the immutable built-in artifact while the caller writes a turn."""
        source_blocks = prompt_blocks
        if source_turn_id != turn_id:
            async with conn.execute(
                "SELECT prompt_json FROM turns WHERE turn_id = ? AND session_id = ?",
                (source_turn_id, session_id),
            ) as cursor:
                source_row = await cursor.fetchone()
            if source_row is None:
                raise ValueError(f"original requirement source turn not found: {source_turn_id}")
            try:
                source_blocks = json.loads(source_row[0])
            except (json.JSONDecodeError, TypeError) as exc:
                raise ValueError(
                    f"original requirement source turn has invalid prompt blocks: {source_turn_id}"
                ) from exc
        await conn.execute(
            "INSERT INTO artifacts(turn_id, session_id, name, job_id, formatted,"
            " format_json, update_mode, content, created_at, consume, version, source_turn_id)"
            " VALUES (?, ?, ?, NULL, 0, NULL, 'overwrite', ?, ?, 'always', ?, ?)",
            (
                turn_id,
                session_id,
                ORIGINAL_REQUIREMENT_ARTIFACT,
                text_content(source_blocks),
                created_at,
                new_ulid(),
                source_turn_id,
            ),
        )

    async def create_failed_turn(
        self,
        *,
        turn_id: str,
        session_id: str,
        provider: str | None,
        workdir: str,
        prompt_blocks: list[dict],
        error_code: str,
        error_message: str,
        created_at: str,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        auto_choose_enabled: bool = False,
        template_name: str | None = None,
        template_json: str | None = None,
        resumed_from: str | None = None,
        input_source: str = TURN_INPUT_SOURCE_USER,
        original_requirement_turn_id: str | None = None,
        create_original_requirement_artifact: bool = True,
    ) -> None:
        """The explicit close-out of a failed dequeue (design §4.7): construct a failed turn directly without going through the publish path.

        A failure of the normal publish path only raises an exception and does
        not automatically produce a failed turn; when a queued task fails to
        publish after being dequeued (e.g. the workdir was deleted while
        waiting), the drain logic calls this method to close it out: write the
        failed turn row (error_code=dequeue_failed) + materialize the user
        prompt message (not attributed to any job — there is no job row),
        making the failure visible in the session history instead of
        disappearing silently. The turn frame broadcast is done by the caller.
        The three-step write (turn row + message row) is wrapped in one
        transaction, consistent with the other compound writes of the store:
        either both are in or neither is.
        """
        validate_turn_input_source(input_source)
        conn = self._conn
        async with self._txn_lock:
            self._in_explicit_txn = True
            try:
                await conn.execute("BEGIN IMMEDIATE")
            except BaseException:
                self._in_explicit_txn = False
                raise
            try:
                await conn.execute(
                    "INSERT INTO turns(turn_id, session_id, provider, agent, thought_level,"
                    " model, workdir, prompt_json, status, error_code, error_message, created_at, auto_choose_enabled,"
                    " mode, template_name, template_json, resumed_from, input_source,"
                    " original_requirement_turn_id)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        turn_id,
                        session_id,
                        provider,
                        agent,
                        thought_level,
                        model,
                        workdir,
                        json.dumps(prompt_blocks, ensure_ascii=False),
                        "failed",
                        error_code,
                        error_message,
                        created_at,
                        int(auto_choose_enabled),
                        "orchestrated" if template_name else "single",
                        template_name,
                        template_json,
                        resumed_from,
                        input_source,
                        original_requirement_turn_id,
                    ),
                )
                if (
                    original_requirement_turn_id is not None
                    and create_original_requirement_artifact
                ):
                    await self._insert_original_requirement_artifact(
                        conn=conn,
                        turn_id=turn_id,
                        session_id=session_id,
                        source_turn_id=original_requirement_turn_id,
                        prompt_blocks=prompt_blocks,
                        created_at=created_at,
                    )
                # A terminal-state turn is established directly: refresh the session per the "most recent task activity" reading
                # (_commit is skipped while the explicit transaction is in flight; the transaction COMMIT completes the commit)
                await self.touch_session_activity(session_id, created_at)
                await conn.execute(
                    "INSERT INTO messages(turn_id, session_id, message_id, role, origin,"
                    " content_json, content_text, started_at, ended_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        turn_id,
                        session_id,
                        f"p_{turn_id}",
                        "user",
                        "podium",
                        json.dumps(prompt_blocks, ensure_ascii=False),
                        text_content(prompt_blocks),
                        created_at,
                        created_at,
                    ),
                )
            except BaseException:
                self._in_explicit_txn = False
                # Rolling back without an active transaction raises again — swallow it, not masking the original exception
                with contextlib.suppress(Exception):
                    await conn.execute("ROLLBACK")
                raise
            self._in_explicit_txn = False
            await conn.execute("COMMIT")

    async def insert_turn(
        self,
        *,
        turn_id: str,
        session_id: str,
        provider: str | None,
        agent: str | None,
        workdir: str,
        prompt_blocks: list[dict],
        status: str,
        created_at: str,
        thought_level: str | None = None,
        model: str | None = None,
        mode: str = "single",
        template_name: str | None = None,
        template_json: str | None = None,
        resumed_from: str | None = None,
        auto_choose_enabled: bool = False,
        input_source: str = TURN_INPUT_SOURCE_USER,
        original_requirement_turn_id: str | None = None,
        create_original_requirement_artifact: bool = True,
        startup_paths: list[list[str]] | None = None,
    ) -> None:
        """Insert the turn row (starting at pending; the prompt block list is stored as JSON verbatim).

        provider None means an orchestration turn (mode='orchestrated', §4.5:
        no reserved-word marker value is used, and the mode semantics are
        carried by the mode column); template_* is the template snapshot at
        publish time (the reproduction basis); resumed_from is the previous
        link turn identifier on the continuation chain (NULL = not a
        continuation turn). model is the resolved model of a single turn
        (NULL = unspecified; orchestration turns always NULL, Issue #21).
        """
        validate_turn_input_source(input_source)
        if startup_paths is not None:
            validate_startup_paths(startup_paths)
        query = (
            "INSERT INTO turns(turn_id, session_id, provider, agent, thought_level, model,"
            " workdir, prompt_json, prompt_summary, status, created_at, mode, template_name,"
            " template_json, resumed_from, auto_choose_enabled, input_source,"
            " original_requirement_turn_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        values = (
            turn_id,
            session_id,
            provider,
            agent,
            thought_level,
            model,
            workdir,
            json.dumps(prompt_blocks, ensure_ascii=False),
            prompt_summary(prompt_blocks),
            status,
            created_at,
            mode,
            template_name,
            template_json,
            resumed_from,
            int(auto_choose_enabled),
            input_source,
            original_requirement_turn_id,
        )
        if (
            original_requirement_turn_id is None or not create_original_requirement_artifact
        ) and not startup_paths:
            await self._conn.execute(query, values)
            await self._commit()
            return
        async with self._atomic_write() as conn:
            await conn.execute(query, values)
            if original_requirement_turn_id is not None and create_original_requirement_artifact:
                await self._insert_original_requirement_artifact(
                    conn=conn,
                    turn_id=turn_id,
                    session_id=session_id,
                    source_turn_id=original_requirement_turn_id,
                    prompt_blocks=prompt_blocks,
                    created_at=created_at,
                )
            for path_index, path in enumerate(startup_paths or []):
                await conn.execute(
                    "INSERT INTO turn_startup_paths(turn_id, path_index, path_json, created_at)"
                    " VALUES (?, ?, ?, ?)",
                    (turn_id, path_index, json.dumps(path, ensure_ascii=False), created_at),
                )

    async def get_turn(self, turn_id: str) -> dict[str, Any] | None:
        """Take the turn row by id (None when absent)."""
        row = await self._fetch_one("SELECT * FROM turns WHERE turn_id = ?", (turn_id,))
        return _row_to_dict(row) if row is not None else None

    async def get_turn_number(self, session_id: str, turn_id: str) -> int | None:
        """Return the turn's 1-based insertion position within its session."""
        row = await self._fetch_one(
            "SELECT COUNT(*) FROM turns"
            " WHERE session_id = ? AND rowid <= ("
            "   SELECT rowid FROM turns WHERE session_id = ? AND turn_id = ?"
            " )",
            (session_id, session_id, turn_id),
        )
        number = int(row[0]) if row is not None else 0
        return number or None

    async def get_active_turn(self, session_id: str) -> dict[str, Any] | None:
        """The session's in-flight turn (pending/running, taking the latest one; None when absent)."""
        row = await self._fetch_one(
            "SELECT * FROM turns WHERE session_id = ? AND status IN (?, ?)"
            " ORDER BY created_at DESC LIMIT 1",
            (session_id, *NONTERMINAL_STATUSES),
        )
        return _row_to_dict(row) if row is not None else None

    async def list_turns(
        self,
        session_id: str,
        limit: int,
        offset: int,
        *,
        provider: str | None = None,
        mode: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """The session's turn list (in reverse insertion order, §8.3), returning (the current page rows, the total).

        The filtering semantics (C6 §4.11.4 convergence): ?provider= applies
        to all turns (the provider of an orchestration turn is uniformly
        recorded as the entry-step provider); ?mode= filters by mode (single /
        orchestrated; the field is marked deprecated and kept during the
        migration).
        """
        where = ["session_id = ?"]
        values: list[Any] = [session_id]
        if provider is not None:
            where.append("provider = ?")
            values.append(provider)
        if mode is not None:
            where.append("mode = ?")
            values.append(mode)
        clause = " AND ".join(where)
        total = (await self._fetch_one(f"SELECT COUNT(*) FROM turns WHERE {clause}", values))[0]
        values.extend([limit, offset])
        rows = await self._fetch_all(
            f"SELECT * FROM turns WHERE {clause} ORDER BY rowid DESC LIMIT ? OFFSET ?",
            values,
        )
        return [_row_to_dict(row) for row in rows], total

    async def update_turn(self, turn_id: str, **fields: Any) -> None:
        """Update the turn row by fields (column names are hard-validated against the whitelist; dynamic column composition only composes whitelisted columns)."""
        if not fields:
            return
        unknown = set(fields) - TURN_UPDATABLE_COLUMNS
        if unknown:
            raise ValueError(f"these columns cannot be updated on a turn: {sorted(unknown)}")
        status = fields.get("status")
        finished_at = fields.get("finished_at")
        if status in TERMINAL_STATUSES and isinstance(finished_at, str):
            async with self._atomic_write() as conn:
                async with conn.execute(
                    "SELECT started_at, timing_state_json, timing_json"
                    " FROM turns WHERE turn_id = ?",
                    (turn_id,),
                ) as cursor:
                    timing_row = await cursor.fetchone()
                if timing_row is None:
                    return
                terminal_fields = dict(fields)
                if timing_row[2] is None:
                    terminal_fields["timing_json"] = _finish_timing_json(
                        started_at=timing_row[0],
                        timing_state_json=timing_row[1],
                        finished_at=finished_at,
                    )
                terminal_fields["timing_state_json"] = None
                columns = ", ".join(f"{name} = ?" for name in terminal_fields)
                values = [*terminal_fields.values(), turn_id]
                await conn.execute(f"UPDATE turns SET {columns} WHERE turn_id = ?", values)
            return
        columns = ", ".join(f"{name} = ?" for name in fields)
        values = [*fields.values(), turn_id]
        await self._conn.execute(f"UPDATE turns SET {columns} WHERE turn_id = ?", values)
        await self._commit()

    async def record_session_started(
        self, turn_id: str, *, started_at: str, agent_session_id: str | None
    ) -> None:
        """Save session establishment without replacing the task start time.

        The process-launch transaction normally sets started_at first. The
        COALESCE also supports an attached connection that reaches this write
        without that transaction, while keeping the earlier launch boundary
        when both writes occur.
        """
        await self._conn.execute(
            "UPDATE turns SET started_at = COALESCE(started_at, ?),"
            " agent_session_id = ? WHERE turn_id = ?",
            (started_at, agent_session_id, turn_id),
        )
        await self._commit()

    async def mark_nonterminal_incomplete(self, error_code: str, finished_at: str) -> int:
        """Startup recovery (D14): batch-mark non-terminal turns as incomplete, returning the number of affected rows.

        The exception (§4.10.3): turns containing a declared wait stay running
        — a human can still submit and the flow continues. An agent_question
        wait has a process (which is necessarily dead after a restart) and is
        not in the exception -> marked as incomplete.

        Each marked turn just reached a terminal state, so its message_chunk
        events and its superseded tool_call patches are removed in the same
        transaction (Issue #331): no manager finalization runs for a turn the
        process death interrupted, and the rows would otherwise never be
        deleted.
        """
        async with self._atomic_write() as conn:
            async with conn.execute(
                "SELECT turn_id, started_at, timing_state_json, timing_json FROM turns"
                " WHERE status IN (?, ?)"
                " AND turn_id NOT IN"
                " (SELECT turn_id FROM jobs WHERE status = 'waiting_human'"
                "  AND (wait_kind IS NULL OR wait_kind = ?))" + self._managed_operation_filter(),
                (*NONTERMINAL_STATUSES, WAIT_KIND_DECLARED),
            ) as cursor:
                rows = await cursor.fetchall()
            for turn_id, started_at, timing_state_json, timing_json in rows:
                final_timing_json = timing_json or _finish_timing_json(
                    started_at=started_at,
                    timing_state_json=timing_state_json,
                    finished_at=finished_at,
                )
                await conn.execute(
                    "UPDATE turns SET status = 'incomplete', error_code = ?,"
                    " finished_at = ?, timing_state_json = NULL, timing_json = ?"
                    " WHERE turn_id = ?",
                    (error_code, finished_at, final_timing_json, turn_id),
                )
                await conn.execute(
                    "DELETE FROM events WHERE turn_id = ? AND event = 'message_chunk'",
                    (turn_id,),
                )
                await self.delete_turn_tool_intermediate_rows(turn_id, conn=conn)
        return len(rows)

    async def mark_nonterminal_timing_interrupted(self, resumed_at: str) -> int:
        """Stop active timing instances during startup recovery.

        The cursor moves directly to the recovery timestamp, so the next
        transition cannot charge the unobserved process downtime. Timing
        states and their active execution instances change in one transaction.
        """
        async with self._atomic_write() as conn:
            async with conn.execute(
                "SELECT turn_id, started_at, timing_state_json FROM turns"
                " WHERE status IN (?, ?) AND started_at IS NOT NULL"
                " AND timing_state_json IS NOT NULL" + self._managed_operation_filter(),
                NONTERMINAL_STATUSES,
            ) as cursor:
                rows = await cursor.fetchall()
            for turn_id, started_at, timing_state_json in rows:
                state = load_timing_state(timing_state_json, started_at=started_at)
                mark_interrupted(state, resumed_at=resumed_at)
                await conn.execute(
                    "UPDATE turns SET timing_state_json = ? WHERE turn_id = ?",
                    (dump_timing_state(state), turn_id),
                )
        return len(rows)

    async def mark_interrupted_jobs_error_code(
        self, turn_ids: list[str], *, error_code: str
    ) -> int:
        """Give the shutdown-reconciled incomplete jobs of these turns the interrupted error code (Issue #231).

        Scoped to the given turn ids (this shutdown's turns only — history
        rows are never touched); only incomplete jobs without an error code
        are updated, so a job that already carries a reason keeps it.
        """
        if not turn_ids:
            return 0
        placeholders = ", ".join("?" for _ in turn_ids)
        cursor = await self._conn.execute(
            "UPDATE jobs SET error_code = ?"
            f" WHERE turn_id IN ({placeholders})"
            " AND status = 'incomplete' AND error_code IS NULL",
            (error_code, *turn_ids),
        )
        await self._commit()
        return cursor.rowcount or 0

    async def select_interrupted_turns(self) -> list[dict[str, Any]]:
        """Read the turns a restart interrupted: incomplete + server_restarted, the newest per session.

        Called after the batch mark (Issue #225 / #231), so one query covers
        both interruption shapes: turns the recovery just marked (a hard kill)
        and turns the previous graceful shutdown already wrote itself. Only the
        session's newest turn counts — an older interrupted turn the user
        already moved past (a newer turn exists) is not auto-continued.
        Declared-waiting turns never appear (they stay running and are
        continued by a human submit, not by a new input).
        """
        rows = await self._fetch_all(
            "SELECT t.* FROM turns t"
            " JOIN (SELECT session_id, MAX(rowid) AS max_rowid FROM turns"
            "       GROUP BY session_id) latest"
            "   ON latest.session_id = t.session_id AND latest.max_rowid = t.rowid"
            " WHERE t.status = 'incomplete' AND t.error_code = 'server_restarted'"
            " AND NOT EXISTS ("
            "   SELECT 1 FROM jobs j WHERE j.turn_id = t.turn_id"
            "    AND j.status = 'waiting_human'"
            "    AND (j.wait_kind IS NULL OR j.wait_kind = ?))"
            + self._managed_operation_filter("t.turn_id"),
            (WAIT_KIND_DECLARED,),
        )
        return [_row_to_dict(row) for row in rows]

    # ---- job (step execution row; simple turns also have an implicit _main job since C1) ----

    async def insert_job(
        self,
        *,
        job_id: str,
        turn_id: str,
        session_id: str,
        kind: str,
        step_id: str,
        iteration: int,
        seq: int,
        provider: str,
        agent: str | None,
        workdir: str,
        prompt_json: str,
        status: str,
        created_at: str,
        conversation: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        wait_kind: str | None = None,
        waiting_request_json: str | None = None,
        inputs_json: str | None = None,
        attempt_no: int | None = None,
        previous_job_id: str | None = None,
        step_type: str | None = None,
        record_type: str | None = None,
        record_payload: dict[str, Any] | None = None,
    ) -> None:
        """Insert the job row (starting at pending; the prompt original text is stored as JSON, the reproduction basis).

        wait_kind only has a value on a waiting job (declared = the wait of a
        template-declared human step; agent_question = an agent-requested
        pause); the same for waiting_request_json — the original text of the
        waiting human request (the declared path is composed by the engine from
        the step config and the marker contract; the agent_question path is
        written verbatim from the baton event). model is the model the job
        spawns with (single turns; NULL for orchestration steps, Issue #21).
        inputs_json is the input snapshot of this job's prompt assembly (which
        keys were read / missing — the observability record of what the step
        saw; NULL for jobs without an assembly). attempt_no / previous_job_id
        record the multi-candidate attempts of an agent step (1-based position
        within one step entry; the failed job this attempt replaced; NULL
        elsewhere). step_type is the template step kind taken from the turn's
        template snapshot at creation (agent / human / for_each /
        loop_count_detector); NULL on jobs that are not a template step (the
        simple turn's _main job, formatter jobs) — the row's kind column stays
        the first-hand identification for those.

        record_type / record_payload (both set or both absent) append the
        job's first execution record — the human request of a human step, the
        computation of a built-in step — committed in the same transaction as
        the job row, so the record can never lag the status it explains (the
        fresh job's record is always index 1).
        """
        if (record_type is None) != (record_payload is None):
            raise ValueError("record_type and record_payload must be given together")
        waiting_revision = str(uuid.uuid4()) if status == "waiting_human" else None
        if record_type is not None:
            _validate_execution_payload(record_type, record_payload)
            async with self._atomic_write() as txn:
                await self._insert_job_row(
                    conn=txn,
                    job_id=job_id,
                    turn_id=turn_id,
                    session_id=session_id,
                    kind=kind,
                    step_id=step_id,
                    iteration=iteration,
                    seq=seq,
                    provider=provider,
                    agent=agent,
                    workdir=workdir,
                    conversation=conversation,
                    thought_level=thought_level,
                    model=model,
                    prompt_json=prompt_json,
                    status=status,
                    created_at=created_at,
                    wait_kind=wait_kind,
                    waiting_request_json=waiting_request_json,
                    waiting_revision=waiting_revision,
                    inputs_json=inputs_json,
                    attempt_no=attempt_no,
                    previous_job_id=previous_job_id,
                    step_type=step_type,
                )
                await self._insert_execution_record_row(
                    conn=txn,
                    job_id=job_id,
                    record_index=1,
                    record_type=record_type,
                    payload=record_payload or {},
                    created_at=created_at,
                )
            return
        await self._insert_job_row(
            conn=self._conn,
            job_id=job_id,
            turn_id=turn_id,
            session_id=session_id,
            kind=kind,
            step_id=step_id,
            iteration=iteration,
            seq=seq,
            provider=provider,
            agent=agent,
            workdir=workdir,
            conversation=conversation,
            thought_level=thought_level,
            model=model,
            prompt_json=prompt_json,
            status=status,
            created_at=created_at,
            wait_kind=wait_kind,
            waiting_request_json=waiting_request_json,
            waiting_revision=waiting_revision,
            inputs_json=inputs_json,
            attempt_no=attempt_no,
            previous_job_id=previous_job_id,
            step_type=step_type,
        )
        await self._commit()

    async def _insert_job_row(
        self,
        *,
        conn: aiosqlite.Connection,
        job_id: str,
        turn_id: str,
        session_id: str,
        kind: str,
        step_id: str,
        iteration: int,
        seq: int,
        provider: str,
        agent: str | None,
        workdir: str,
        conversation: str | None,
        thought_level: str | None,
        model: str | None,
        prompt_json: str,
        status: str,
        created_at: str,
        wait_kind: str | None,
        waiting_request_json: str | None,
        inputs_json: str | None,
        attempt_no: int | None,
        previous_job_id: str | None,
        step_type: str | None,
        waiting_revision: str | None = None,
    ) -> None:
        """The raw job insert (no commit; shared by the plain and the transactional paths)."""
        if waiting_revision is None and status == "waiting_human":
            waiting_revision = str(uuid.uuid4())
        await conn.execute(
            "INSERT INTO jobs(job_id, turn_id, session_id, kind, step_id, iteration,"
            " seq, provider, agent, workdir, conversation, thought_level, model, prompt_json,"
            " status, created_at, wait_kind, waiting_request_json, waiting_revision, inputs_json,"
            " attempt_no, previous_job_id, step_type)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                job_id,
                turn_id,
                session_id,
                kind,
                step_id,
                iteration,
                seq,
                provider,
                agent,
                workdir,
                conversation,
                thought_level,
                model,
                prompt_json,
                status,
                created_at,
                wait_kind,
                waiting_request_json,
                waiting_revision,
                inputs_json,
                attempt_no,
                previous_job_id,
                step_type,
            ),
        )

    async def _insert_execution_record_row(
        self,
        *,
        conn: aiosqlite.Connection,
        job_id: str,
        record_index: int,
        record_type: str,
        payload: dict[str, Any],
        created_at: str,
    ) -> None:
        """The raw execution record insert (no commit; shared by the transactional paths).

        The caller has validated the record type and the payload at the write
        entry (insert_execution_record / the transactional methods).
        """
        await conn.execute(
            "INSERT INTO job_execution_records(job_id, record_index, record_type,"
            " created_at, payload_json) VALUES (?, ?, ?, ?, ?)",
            (
                job_id,
                record_index,
                record_type,
                created_at,
                json.dumps(payload, ensure_ascii=False),
            ),
        )

    async def _latest_auto_reply_count(
        self, conn: aiosqlite.Connection, chain_turn_ids: list[str], step_id: str
    ) -> int:
        """The newest completed auto_reply count of one step instance on a continuation chain.

        GitLab #276 (templates.md §4.4.4): the value is the replied_count_after
        of the instance's most recently completed job's builtin_completed
        record. The record's AUTOINCREMENT id is the actual completion order:
        every completion commits its record in its own serialized transaction,
        so a bigger id always means a later commit, across turns as well as
        within one turn (created_at / seq cannot promise that: the timestamp
        is taken before the commit and seq is only ordered inside one turn).
        0 when the instance has no completed record on the chain. Call only
        inside a transaction that serializes against other writes of the same
        instance.
        """
        if not chain_turn_ids:
            return 0
        placeholders = ", ".join("?" for _ in chain_turn_ids)
        async with conn.execute(
            "SELECT r.payload_json FROM job_execution_records r"
            " JOIN jobs j ON j.job_id = r.job_id"
            f" WHERE j.turn_id IN ({placeholders}) AND j.step_id = ?"
            " AND j.status = 'completed' AND r.record_type = 'builtin_completed'"
            " ORDER BY r.id DESC LIMIT 1",
            (*chain_turn_ids, step_id),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return 0
        # The write entry (_validate_execution_payload) guarantees the shape of
        # every saved record, so this reader just consumes the value - no
        # structural or type re-checks on the read path.
        payload = json.loads(row[0])
        return int(payload["output"]["replied_count_after"])

    async def insert_auto_reply_completion(
        self,
        *,
        job: dict[str, Any],
        chain_turn_ids: list[str],
        step_id: str,
        response_name: str,
        boolean_name: str,
        step_response_consume: str,
        max_reply_count: int,
        auto_reply_content: str,
    ) -> dict[str, Any]:
        """Save one auto_reply step completion as a single serialized transaction.

        GitLab #276 (templates.md §4.4.4): the count is read back from the
        newest completed record of the same step instance on the continuation
        chain inside the same transaction that writes the job row, its
        builtin_completed record and the two built-in artifact entries
        (<step_id>.step_response and the boolean <step_id>.auto_reply).
        Entries of the same instance are serialized by this transaction, so no
        two of them can compute from the same old count, and a failed write
        leaves nothing behind; routing is evaluated only after the commit.

        job carries the insert_job row fields except record_type /
        record_payload (the record is composed here). Returns the computed
        output values (step_response, auto_reply, replied_count_before,
        replied_count_after).

        The two built-in artifact entries go through the same size cap as
        write_artifact, checked against the actual output (the empty string
        at the limit is always fine, however large the configured text is);
        an oversized entry raises ArtifactOverflow and the transaction rolls
        back, so no partial completion survives.
        """
        # Imported here: artifacts imports this module, so a top-level import
        # would form a cycle (same pattern as resume.py).
        from podium.conductor.artifacts import MAX_ARTIFACT_BYTES, ArtifactOverflow

        async with self._atomic_write() as txn:
            replied_before = await self._latest_auto_reply_count(txn, chain_turn_ids, step_id)
            if replied_before < max_reply_count:
                response_text = auto_reply_content
                auto_reply = True
                replied_after = replied_before + 1
            else:
                # The limit is reached: reply with an empty text and reset the
                # count, so the next entry starts the budget over.
                response_text = ""
                auto_reply = False
                replied_after = 0
            record_payload = {
                "step_type": "auto_reply",
                "inputs": [
                    {
                        "max_reply_count": max_reply_count,
                        "auto_reply_content": auto_reply_content,
                    }
                ],
                "output": {
                    "step_response": response_text,
                    "auto_reply": auto_reply,
                    "replied_count_before": replied_before,
                    "replied_count_after": replied_after,
                },
            }
            _validate_execution_payload("builtin_completed", record_payload)
            await self._insert_job_row(conn=txn, **job)
            await self._insert_execution_record_row(
                conn=txn,
                job_id=job["job_id"],
                record_index=1,
                record_type="builtin_completed",
                payload=record_payload,
                created_at=job["created_at"],
            )
            for artifact in (
                {
                    "turn_id": job["turn_id"],
                    "session_id": job["session_id"],
                    "name": response_name,
                    "job_id": job["job_id"],
                    "formatted": False,
                    "format_json": None,
                    "update_mode": "overwrite",
                    "content": response_text,
                    "created_at": job["created_at"],
                    "consume": step_response_consume,
                },
                {
                    "turn_id": job["turn_id"],
                    "session_id": job["session_id"],
                    "name": boolean_name,
                    "job_id": job["job_id"],
                    "formatted": True,
                    "format_json": json.dumps({"type": "boolean"}),
                    "update_mode": "overwrite",
                    "content": json.dumps(auto_reply),
                    "created_at": job["created_at"],
                    "consume": "always",
                },
            ):
                size = len(artifact["content"].encode("utf-8"))
                if MAX_ARTIFACT_BYTES is not None and size > MAX_ARTIFACT_BYTES:
                    raise ArtifactOverflow(
                        f"artifact {artifact['name']!r} content is too large: {size} bytes, "
                        f"PODIUM_MAX_ARTIFACT_BYTES is {MAX_ARTIFACT_BYTES} bytes"
                    )
                await self._upsert_artifact_row(conn=txn, **artifact)
        return {
            "step_response": response_text,
            "auto_reply": auto_reply,
            "replied_count_before": replied_before,
            "replied_count_after": replied_after,
        }

    async def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Take the job row by id (None when absent)."""
        row = await self._fetch_one("SELECT * FROM jobs WHERE job_id = ?", (job_id,))
        return _row_to_dict(row) if row is not None else None

    async def list_jobs_by_turn(self, turn_id: str) -> list[dict[str, Any]]:
        """The job row list of a turn (in ascending seq; the execution order is the seq order)."""
        rows = await self._fetch_all(
            "SELECT * FROM jobs WHERE turn_id = ? ORDER BY seq", (turn_id,)
        )
        return [_row_to_dict(row) for row in rows]

    async def update_job(self, job_id: str, **fields: Any) -> None:
        """Update the job row by fields (column names are hard-validated against the whitelist, same as update_turn)."""
        if not fields:
            return
        unknown = set(fields) - JOB_UPDATABLE_COLUMNS
        if unknown:
            raise ValueError(f"these columns cannot be updated on a job: {sorted(unknown)}")
        columns = ", ".join(f"{name} = ?" for name in fields)
        values = [*fields.values(), job_id]
        await self._conn.execute(f"UPDATE jobs SET {columns} WHERE job_id = ?", values)
        await self._commit()

    async def start_job_execution(
        self,
        *,
        turn_id: str,
        job_id: str,
        launch_id: str,
        started_at: str,
    ) -> int:
        """Mark a successful process launch and allocate its execution index.

        The turn's running state, its timing document, and the job's running
        state are written in one transaction. Repeating the call with the same
        launch identifier returns the same execution index. A new launch for
        the same job receives the next index, including after a process restart
        because prior instances remain in the persisted timing document.

        Example:
            index = await store.start_job_execution(
                turn_id="tn_example",
                job_id="jb_example",
                launch_id="f6fd7b7d-5c2c-4c33-8c06-fd2d20c3fd83",
                started_at="2026-11-24T00:00:00.000Z",
            )
        """
        async with self._atomic_write() as conn:
            async with conn.execute(
                "SELECT started_at, timing_state_json FROM turns WHERE turn_id = ?",
                (turn_id,),
            ) as cursor:
                turn = await cursor.fetchone()
            if turn is None:
                raise ValueError(f"turn {turn_id!r} does not exist")
            async with conn.execute(
                "SELECT started_at FROM jobs WHERE job_id = ? AND turn_id = ?",
                (job_id, turn_id),
            ) as cursor:
                job = await cursor.fetchone()
            if job is None:
                raise ValueError(f"job {job_id!r} does not belong to turn {turn_id!r}")

            timing_started_at = turn[0] or started_at
            state = load_timing_state(turn[1], started_at=timing_started_at)
            execution_index = allocate_execution(
                state,
                job_id=job_id,
                launch_id=launch_id,
                at=started_at,
            )
            await conn.execute(
                "UPDATE turns SET status = 'running',"
                " started_at = COALESCE(started_at, ?), timing_state_json = ?"
                " WHERE turn_id = ?",
                (started_at, dump_timing_state(state), turn_id),
            )
            await conn.execute(
                "UPDATE jobs SET status = 'running', started_at = COALESCE(started_at, ?)"
                " WHERE job_id = ? AND turn_id = ?",
                (started_at, job_id, turn_id),
            )
        return execution_index

    async def bind_job_execution(
        self,
        *,
        turn_id: str,
        job_id: str,
        execution_index: int,
        baton_instance: str,
        baton_version: str | None,
        bound_at: str,
    ) -> None:
        """Bind one baton process to its persisted timing instance.

        Reconnecting with the same baton instance repeats the same transition.
        The timing document and the public turn and job fields change in one
        transaction.
        """
        async with self._atomic_write() as conn:
            state = await self._load_timing_state(conn, turn_id)
            attach_baton_instance(
                state,
                job_id=job_id,
                execution_index=execution_index,
                baton_instance=baton_instance,
                at=bound_at,
            )
            timing_json = dump_timing_state(state)
            turn_cursor = await conn.execute(
                "UPDATE turns SET timing_state_json = ?, baton_instance = ?,"
                " baton_version = ? WHERE turn_id = ?",
                (timing_json, baton_instance, baton_version, turn_id),
            )
            job_cursor = await conn.execute(
                "UPDATE jobs SET baton_instance = ?, baton_version = ?"
                " WHERE job_id = ? AND turn_id = ?",
                (baton_instance, baton_version, job_id, turn_id),
            )
            if not turn_cursor.rowcount or not job_cursor.rowcount:
                raise ValueError("the execution binding target does not exist")

    async def finish_job_execution(
        self,
        *,
        turn_id: str,
        job_id: str,
        execution_index: int,
        status: str,
        exit_code: int,
        error_code: str | None,
        error_message: str | None,
        finished_at: str,
    ) -> None:
        """Finish a process execution and deactivate its timing instance."""
        async with self._atomic_write() as conn:
            state = await self._load_timing_state(conn, turn_id)
            deactivate_execution(
                state,
                job_id=job_id,
                execution_index=execution_index,
                at=finished_at,
            )
            cursor = await conn.execute(
                "UPDATE jobs SET status = ?, exit_code = ?, error_code = ?,"
                " error_message = ?, finished_at = ?, wait_kind = NULL,"
                " waiting_request_json = NULL, waiting_revision = NULL"
                " WHERE job_id = ? AND turn_id = ?",
                (
                    status,
                    exit_code,
                    error_code,
                    error_message,
                    finished_at,
                    job_id,
                    turn_id,
                ),
            )
            if not cursor.rowcount:
                raise ValueError("the execution finish target does not exist")
            await conn.execute(
                "UPDATE turns SET timing_state_json = ? WHERE turn_id = ?",
                (dump_timing_state(state), turn_id),
            )

    async def _load_timing_state(self, conn: aiosqlite.Connection, turn_id: str) -> dict[str, Any]:
        """Load an existing timing state inside its caller's transaction."""
        async with conn.execute(
            "SELECT started_at, timing_state_json FROM turns WHERE turn_id = ?",
            (turn_id,),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            raise ValueError(f"turn {turn_id!r} does not exist")
        if row[0] is None or row[1] is None:
            raise ValueError(f"turn {turn_id!r} has no active timing state")
        return load_timing_state(row[1], started_at=row[0])

    async def mark_nonterminal_jobs_incomplete(self, error_code: str, finished_at: str) -> int:
        """Startup recovery: batch-mark non-terminal jobs as incomplete, returning the number of affected rows.

        The exception (§4.10.3): a declared-waiting job has no process and no
        in-flight computation, and stays waiting after a restart. An
        agent_question-waiting job has a process (necessarily dead after a
        restart) -> marked as incomplete, with the wait information cleared at
        the same time.
        """
        cursor = await self._conn.execute(
            "UPDATE jobs SET status = 'incomplete', error_code = ?, finished_at = ?,"
            " wait_kind = NULL, waiting_request_json = NULL, waiting_revision = NULL"
            " WHERE (status IN (?, ?) OR (status = 'waiting_human' AND wait_kind = ?))"
            + self._managed_operation_filter(),
            (error_code, finished_at, *NONTERMINAL_STATUSES, WAIT_KIND_AGENT_QUESTION),
        )
        await self._commit()
        return cursor.rowcount or 0

    # ---- job execution records (job_execution_records; the per-job execution
    # facts captured at execution time — what was prepared, asked, answered,
    # computed — design §4.1) ----

    async def insert_execution_record(
        self,
        *,
        job_id: str,
        record_index: int,
        record_type: str,
        payload: dict[str, Any],
        created_at: str,
    ) -> None:
        """Append one execution record to a job (the only write entry of job_execution_records).

        record_index must be a true positive integer (bool and float are
        rejected) and must continue the job's record sequence exactly: records
        number strictly from 1 without gaps, so each insert is
        max(existing) + 1 (the first insert must be 1). record_type must be
        one of EXECUTION_RECORD_TYPES, and the payload must match the shape
        that type requires (_validate_execution_payload); a send attempt must
        reference an earlier prompt_prepared record of the same job, and a
        human answer must reference an earlier human_requested record of the
        same job whose phase matches the answer's phase. All of these checks
        live here, at the write entry, and nowhere else; readers consume what
        was saved. The job must exist (the table's foreign key enforces that
        at insert time). payload is stored as its JSON text
        (ensure_ascii=False, so user and agent text stay verbatim).
        """
        if not isinstance(record_index, int) or isinstance(record_index, bool):
            raise ValueError("record_index must be a positive integer")
        if record_type not in EXECUTION_RECORD_TYPES:
            raise ValueError(
                f"unknown execution record type: {record_type!r}"
                f" (expected one of {sorted(EXECUTION_RECORD_TYPES)})"
            )
        _validate_execution_payload(record_type, payload)
        expected_index = await self.max_execution_record_index(job_id) + 1
        if record_index != expected_index:
            raise ValueError(
                "record_index must continue the job's record sequence strictly from 1"
                f" without gaps: expected {expected_index}, got {record_index}"
            )
        if (
            record_type == "prompt_dispatch_attempted"
            and await self._execution_record_payload(
                job_id, payload["prepared_record_index"], "prompt_prepared"
            )
            is None
        ):
            raise ValueError(
                "prepared_record_index must reference an earlier prompt_prepared"
                " record of the same job"
            )
        if record_type == "human_answered":
            request_payload = await self._execution_record_payload(
                job_id, payload["request_record_index"], "human_requested"
            )
            if request_payload is None:
                raise ValueError(
                    "request_record_index must reference an earlier human_requested"
                    " record of the same job"
                )
            if request_payload.get("phase") != payload["phase"]:
                raise ValueError(
                    "the answered phase must match the referenced question's phase"
                    f" ({payload['phase']!r} answered a"
                    f" {request_payload.get('phase')!r} question)"
                )
        await self._conn.execute(
            "INSERT INTO job_execution_records(job_id, record_index, record_type,"
            " created_at, payload_json) VALUES (?, ?, ?, ?, ?)",
            (
                job_id,
                record_index,
                record_type,
                created_at,
                json.dumps(payload, ensure_ascii=False),
            ),
        )
        await self._commit()

    async def _execution_record_payload(
        self, job_id: str, record_index: int, record_type: str
    ) -> dict[str, Any] | None:
        """The stored payload of the job's record with this index and type (None when absent).

        The reference target of a send attempt / human answer: existence proves
        the reference points at an earlier record of the same job, and the
        payload carries the question's phase for the answer match.
        """
        row = await self._fetch_one(
            "SELECT payload_json FROM job_execution_records"
            " WHERE job_id = ? AND record_index = ? AND record_type = ?",
            (job_id, record_index, record_type),
        )
        return json.loads(row[0]) if row is not None else None

    async def _latest_execution_record(
        self, job_id: str, record_type: str, *, conn: aiosqlite.Connection | None = None
    ) -> tuple[int, dict[str, Any]] | None:
        """The job's latest record of this type as (record_index, payload); None when absent.

        The question actually being answered (the latest human_requested), not
        the first one — a two-phase wait asks twice and each answer matches its
        own question. Pass the transaction's connection when reading inside an
        atomic write group (the reads must see the group's own earlier
        statements).
        """
        read_conn = conn if conn is not None else self._conn
        row = await self._fetch_one(
            "SELECT record_index, payload_json FROM job_execution_records"
            " WHERE job_id = ? AND record_type = ?"
            " ORDER BY record_index DESC LIMIT 1",
            (job_id, record_type),
            conn=read_conn,
        )
        if row is None:
            return None
        return int(row[0]), json.loads(row[1])

    async def append_prompt_dispatch_records(
        self,
        job_id: str,
        *,
        purpose: str,
        blocks: list[dict[str, Any]],
        redactions: list[dict[str, Any]],
        created_at: str,
    ) -> None:
        """Record one prompt dispatch of a job: the prepared display copy plus the send attempt, in one transaction.

        Written at the common send entry, before the prompt frame goes out —
        first the facts are saved, then the dispatch starts. The prepared
        record carries purpose (initial / format_retry), the display block
        copy and the redaction notes; the attempted record references the
        prepared one. An attempt does not mean the provider received anything.
        A crash before this call leaves no records (nothing was sent either);
        a crash after it leaves the known facts without any reception claim.
        The sequence numbers are taken inside the transaction (after BEGIN),
        so two concurrent dispatches of the same job can never take the same
        next index.
        """
        prepared_payload = {"purpose": purpose, "blocks": blocks, "redactions": redactions}
        _validate_execution_payload("prompt_prepared", prepared_payload)
        async with self._atomic_write() as txn:
            prepared_index = await self.max_execution_record_index(job_id, conn=txn) + 1
            await self._insert_execution_record_row(
                conn=txn,
                job_id=job_id,
                record_index=prepared_index,
                record_type="prompt_prepared",
                payload=prepared_payload,
                created_at=created_at,
            )
            await self._insert_execution_record_row(
                conn=txn,
                job_id=job_id,
                record_index=prepared_index + 1,
                record_type="prompt_dispatch_attempted",
                payload={"prepared_record_index": prepared_index},
                created_at=created_at,
            )

    async def max_execution_record_index(
        self, job_id: str, *, conn: aiosqlite.Connection | None = None
    ) -> int:
        """The job's largest persisted record_index (0 when the job has no records).

        The 0 start matches the pagination and revision conventions: both treat
        "no records" as 0, never as an absent value. Pass the transaction's
        connection when reading inside an atomic write group: the sequence
        number must be taken after the group's BEGIN, so two concurrent groups
        can never take the same next index.
        """
        read_conn = conn if conn is not None else self._conn
        row = await self._fetch_one(
            "SELECT COALESCE(MAX(record_index), 0) FROM job_execution_records WHERE job_id = ?",
            (job_id,),
            conn=read_conn,
        )
        return int(row[0])

    async def list_execution_records(
        self, job_id: str, *, after: int = 0, limit: int = 50
    ) -> list[dict[str, Any]]:
        """The job's execution records after `after`, ascending by record_index, at most `limit` rows.

        `after` is the record_index already seen (0 on the first page); the
        page contains the next `limit` rows by index order. Each row is a dict
        with the stored columns plus the parsed payload (payload_json ->
        payload). Reading neither consumes nor rewrites anything: repeated
        reads return the same rows.
        """
        rows = await self._fetch_all(
            "SELECT id, job_id, record_index, record_type, created_at, payload_json"
            " FROM job_execution_records WHERE job_id = ? AND record_index > ?"
            " ORDER BY record_index LIMIT ?",
            (job_id, after, limit),
        )
        records: list[dict[str, Any]] = []
        for id_value, job, index, record_type, created_at, payload_json in rows:
            records.append(
                {
                    "id": id_value,
                    "job_id": job,
                    "record_index": index,
                    "record_type": record_type,
                    "created_at": created_at,
                    "payload": json.loads(payload_json),
                }
            )
        return records

    async def execution_records_page(
        self, job_id: str, *, after: int = 0, limit: int = 50
    ) -> dict[str, Any]:
        """One page of the job's execution records together with its snapshot facts.

        The page (ascending record_index, at most `limit` rows after `after`),
        `has_more`, `next_after` and `revision` are read inside one
        transaction on the dedicated connection, so the response cannot mix a
        page from one moment with a revision from a later one (a concurrent
        append lands after the snapshot, not inside it). One extra row
        answers has_more without a second query.
        """
        async with self._atomic_write() as txn:
            async with txn.execute(
                "SELECT id, job_id, record_index, record_type, created_at, payload_json"
                " FROM job_execution_records WHERE job_id = ? AND record_index > ?"
                " ORDER BY record_index LIMIT ?",
                (job_id, after, limit + 1),
            ) as cursor:
                rows = await cursor.fetchall()
            async with txn.execute(
                "SELECT COALESCE(MAX(record_index), 0) FROM job_execution_records WHERE job_id = ?",
                (job_id,),
            ) as cursor:
                revision = (await cursor.fetchone())[0]
        records: list[dict[str, Any]] = []
        for id_value, job, index, record_type, created_at, payload_json in rows[:limit]:
            records.append(
                {
                    "id": id_value,
                    "job_id": job,
                    "record_index": index,
                    "record_type": record_type,
                    "created_at": created_at,
                    "payload": json.loads(payload_json),
                }
            )
        return {
            "items": records,
            "has_more": len(rows) > limit,
            "next_after": records[-1]["record_index"] if records else after,
            "revision": int(revision),
        }

    async def execution_summary_inputs(self, job_id: str) -> dict[str, Any]:
        """The record facts the execution summary is built from, in targeted reads.

        Reads only what the summary needs: the prompt-record counts and the
        latest indexes per type (the per-purpose split comes from a
        json_extract over the small purpose field, never the prompt text),
        plus the latest human question / answer / built-in result payloads
        (small records). The full prompt blocks stay on the detail endpoint.
        Returns revision (0 when the job has no records), prepared_count,
        format_retry_count, latest_prepared_index, latest_attempted_index,
        latest_requested, latest_answered, latest_builtin — the *_latest
        entries as {"index", "payload"} or None.
        """
        (
            latest_prepared,
            latest_attempted,
            format_retry_count,
            revision,
        ) = await self._fetch_one(
            "SELECT"
            " COALESCE(MAX(CASE WHEN record_type = 'prompt_prepared' THEN record_index END), 0),"
            " COALESCE(MAX(CASE WHEN record_type = 'prompt_dispatch_attempted'"
            "  THEN record_index END), 0),"
            " COALESCE(SUM(CASE WHEN record_type = 'prompt_prepared'"
            "  AND json_extract(payload_json, '$.purpose') = 'format_retry'"
            "  THEN 1 ELSE 0 END), 0),"
            " COALESCE(MAX(record_index), 0)"
            " FROM job_execution_records WHERE job_id = ?",
            (job_id,),
        )
        facts: dict[str, Any] = {
            "revision": int(revision),
            "prepared_count": 0,
            "format_retry_count": int(format_retry_count),
            "latest_prepared_index": int(latest_prepared) or None,
            "latest_attempted_index": int(latest_attempted) or None,
            "latest_requested": None,
            "latest_answered": None,
            "latest_builtin": None,
        }
        if revision:
            facts["prepared_count"] = (
                await self._fetch_one(
                    "SELECT COUNT(*) FROM job_execution_records"
                    " WHERE job_id = ? AND record_type = 'prompt_prepared'",
                    (job_id,),
                )
            )[0]
        for key, record_type in (
            ("latest_requested", "human_requested"),
            ("latest_answered", "human_answered"),
            ("latest_builtin", "builtin_completed"),
        ):
            latest = await self._latest_execution_record(job_id, record_type)
            facts[key] = {"index": latest[0], "payload": latest[1]} if latest is not None else None
        return facts

    async def get_last_turn(self, session_id: str) -> dict[str, Any] | None:
        """The session's most recent turn (for the bridge decision; None when absent)."""
        row = await self._fetch_one(
            "SELECT * FROM turns WHERE session_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (session_id,),
        )
        return _row_to_dict(row) if row is not None else None

    async def get_previous_turn(self, session_id: str, turn_id: str) -> dict[str, Any] | None:
        """The session's most recent turn other than the given one (Issue #289).

        The fresh-native-session fallback of a simple turn reads the previous
        turn's input and result as the task context: a continuation input like
        "again" alone cannot drive a brand-new agent session. None when the
        given turn is the session's first.
        """
        row = await self._fetch_one(
            "SELECT * FROM turns WHERE session_id = ? AND turn_id != ?"
            " ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (session_id, turn_id),
        )
        return _row_to_dict(row) if row is not None else None

    async def get_previous_turn_with_result(
        self, session_id: str, turn_id: str
    ) -> dict[str, Any] | None:
        """The session's most recent earlier turn that produced a result (Issue #289).

        "Produced a result" = a non-empty response_text. The fallback's saved
        progress must come from the latest turn that actually completed: an
        intermediate turn that itself died during startup has no result to
        give (the confirmed failure episode: a finished turn, then a
        startup-failed turn, then a continuation "again" — the fresh session
        needs the finished turn's result, not the failed one's absence).
        """
        row = await self._fetch_one(
            "SELECT * FROM turns WHERE session_id = ? AND turn_id != ?"
            " AND response_text IS NOT NULL AND TRIM(response_text) != ''"
            " ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (session_id, turn_id),
        )
        return _row_to_dict(row) if row is not None else None

    async def get_waiting_human_job(self, turn_id: str) -> dict[str, Any] | None:
        """The turn's waiting_human job (the in-flight wait of a human confirmation node; None when absent)."""
        row = await self._fetch_one(
            "SELECT * FROM jobs WHERE turn_id = ? AND kind = 'step'"
            " AND status = 'waiting_human' ORDER BY seq DESC LIMIT 1",
            (turn_id,),
        )
        return _row_to_dict(row) if row is not None else None

    async def turn_is_waiting_human(self, turn_id: str) -> bool:
        """Turn is waiting human."""
        return (
            await self._fetch_one(
                "SELECT 1 FROM jobs WHERE turn_id = ? AND kind = 'step'"
                " AND status = 'waiting_human' LIMIT 1",
                (turn_id,),
            )
            is not None
        )

    async def has_managed_answer_receipt(self, turn_id: str, answer_id: str) -> bool:
        """Return whether a managed answer changed the local wait state."""
        row = await self._fetch_one(
            """
            SELECT 1
              FROM job_execution_records AS record
              JOIN jobs AS job ON job.job_id=record.job_id
             WHERE job.turn_id=? AND record.record_type='human_answered'
               AND json_extract(record.payload_json,'$.managed_answer_id')=?
            UNION ALL
            SELECT 1
              FROM messages
             WHERE turn_id=? AND message_id=?
            LIMIT 1
            """,
            (turn_id, answer_id, turn_id, f"ma_{answer_id}"),
        )
        return row is not None

    async def complete_human_job(
        self, job_id: str, *, finished_at: str, answer: dict[str, Any] | None = None
    ) -> bool:
        """Complete human job."""
        if answer is None:
            cursor = await self._conn.execute(
                "UPDATE jobs SET status = 'completed', finished_at = ?,"
                " wait_kind = NULL, waiting_request_json = NULL, waiting_revision = NULL"
                " WHERE job_id = ? AND status = 'waiting_human'",
                (finished_at, job_id),
            )
            await self._commit()
            return bool(cursor.rowcount)
        async with self._atomic_write() as txn:
            cursor = await txn.execute(
                "UPDATE jobs SET status = 'completed', finished_at = ?,"
                " wait_kind = NULL, waiting_request_json = NULL, waiting_revision = NULL"
                " WHERE job_id = ? AND status = 'waiting_human'",
                (finished_at, job_id),
            )
            applied = bool(cursor.rowcount)
            if applied:
                question = await self._latest_execution_record(job_id, "human_requested", conn=txn)
                if question is not None:
                    question_index, question_payload = question
                    record_payload = {
                        "request_record_index": question_index,
                        "phase": question_payload.get("phase"),
                        **answer,
                    }
                    _validate_execution_payload("human_answered", record_payload)
                    await self._insert_execution_record_row(
                        conn=txn,
                        job_id=job_id,
                        record_index=question_index + 1,
                        record_type="human_answered",
                        payload=record_payload,
                        created_at=finished_at,
                    )
        return applied

    async def interrupt_waiting_human_job(
        self, job_id: str, *, error_code: str, finished_at: str
    ) -> bool:
        """A shutdown wake lands the interrupted state: waiting_human -> incomplete (Issue #231).

        Same shape the startup recovery writes for an agent_question wait
        (status incomplete + error_code, wait information cleared), so a
        graceful shutdown and a hard kill leave identical data and the
        startup auto-continue can pick the session up. Returns False when the
        job is no longer waiting (a concurrent submit won the race).
        """
        cursor = await self._conn.execute(
            "UPDATE jobs SET status = 'incomplete', error_code = ?, finished_at = ?,"
            " wait_kind = NULL, waiting_request_json = NULL, waiting_revision = NULL"
            " WHERE job_id = ? AND status = 'waiting_human'",
            (error_code, finished_at, job_id),
        )
        await self._commit()
        return bool(cursor.rowcount)

    async def cancel_waiting_human_job(self, job_id: str, *, finished_at: str) -> bool:
        """A wait cancellation lands: waiting_human -> cancelled (a state guard, §4.10.3).

        Returns False when the job has already been landed by a concurrent
        submit (completed) — the caller should ignore the timeout / cancel
        flag and continue as completed.
        """
        cursor = await self._conn.execute(
            "UPDATE jobs SET status = 'cancelled', finished_at = ?,"
            " wait_kind = NULL, waiting_request_json = NULL, waiting_revision = NULL"
            " WHERE job_id = ? AND status = 'waiting_human'",
            (finished_at, job_id),
        )
        await self._commit()
        return bool(cursor.rowcount)

    async def switch_waiting_human_request(
        self,
        job_id: str,
        *,
        waiting_request_json: str,
        record_payload: dict[str, Any] | None = None,
        answer: dict[str, Any] | None = None,
    ) -> bool:
        """Switch waiting human request."""
        if record_payload is None and answer is None:
            cursor = await self._conn.execute(
                "UPDATE jobs SET waiting_request_json = ?, waiting_revision = ?"
                " WHERE job_id = ? AND status = 'waiting_human'",
                (waiting_request_json, str(uuid.uuid4()), job_id),
            )
            await self._commit()
            return bool(cursor.rowcount)
        if record_payload is not None:
            _validate_execution_payload("human_requested", record_payload)
        async with self._atomic_write() as txn:
            cursor = await txn.execute(
                "UPDATE jobs SET waiting_request_json = ?, waiting_revision = ?"
                " WHERE job_id = ? AND status = 'waiting_human'",
                (waiting_request_json, str(uuid.uuid4()), job_id),
            )
            applied = bool(cursor.rowcount)
            if applied:
                question = await self._latest_execution_record(job_id, "human_requested", conn=txn)
                if question is not None:
                    question_index, question_payload = question
                    if answer is not None:
                        answered_payload = {
                            "request_record_index": question_index,
                            "phase": question_payload.get("phase"),
                            **answer,
                        }
                        _validate_execution_payload("human_answered", answered_payload)
                        await self._insert_execution_record_row(
                            conn=txn,
                            job_id=job_id,
                            record_index=question_index + 1,
                            record_type="human_answered",
                            payload=answered_payload,
                            created_at=now_ts(),
                        )
                    if record_payload is not None:
                        # The next index is taken from the current maximum
                        # inside the transaction, so the follow-up question
                        # always continues the job's sequence without gaps —
                        # with or without the answer record in between
                        followup_index = await self.max_execution_record_index(job_id, conn=txn) + 1
                        await self._insert_execution_record_row(
                            conn=txn,
                            job_id=job_id,
                            record_index=followup_index,
                            record_type="human_requested",
                            payload=record_payload,
                            created_at=now_ts(),
                        )
        return applied

    async def resume_waiting_agent_job(
        self,
        job_id: str,
        *,
        turn_id: str,
        execution_index: int,
        request_id: str,
        changed_at: str,
    ) -> bool:
        """The wait of an agent question is answered: waiting_human -> running (a state guard).

        Only handles waits with wait_kind=agent_question (the wait of a
        template-declared human step does not go through this path — it is
        landed as completed by complete_human_job). Returns False when the job
        is no longer waiting (a duplicate submit / already cancelled).
        """
        return await self._clear_waiting_agent_job(
            job_id,
            turn_id=turn_id,
            execution_index=execution_index,
            request_id=request_id,
            changed_at=changed_at,
        )

    async def answer_waiting_agent_job(
        self,
        job_id: str,
        *,
        turn_id: str,
        session_id: str,
        execution_index: int,
        request_id: str,
        message_id: str,
        content_text: str,
        changed_at: str,
    ) -> int | None:
        """Save a human answer and finish its wait in one transaction.

        Returns the inserted message row identifier, or ``None`` when the job
        is no longer waiting for this exact request.
        """
        async with self._atomic_write() as conn:
            waiting_request_json = await self._matching_waiting_request_json(
                conn,
                job_id=job_id,
                turn_id=turn_id,
                request_id=request_id,
            )
            if waiting_request_json is None:
                return None
            applied = await self._clear_waiting_agent_job_row(
                conn,
                job_id=job_id,
                turn_id=turn_id,
                execution_index=execution_index,
                request_id=request_id,
                waiting_request_json=waiting_request_json,
                changed_at=changed_at,
            )
            if not applied:
                return None
            return await self._insert_message_row(
                conn,
                turn_id=turn_id,
                session_id=session_id,
                message_id=message_id,
                role="user",
                origin="human",
                content_blocks=[{"type": "text", "text": content_text}],
                content_text=content_text,
                started_at=changed_at,
                ended_at=changed_at,
                job_id=job_id,
                request_id=request_id,
            )

    async def _clear_waiting_agent_job(
        self,
        job_id: str,
        *,
        turn_id: str,
        execution_index: int,
        request_id: str,
        changed_at: str,
    ) -> bool:
        """Clear one agent question and its timing wait in one transaction."""
        async with self._atomic_write() as conn:
            waiting_request_json = await self._matching_waiting_request_json(
                conn,
                job_id=job_id,
                turn_id=turn_id,
                request_id=request_id,
            )
            if waiting_request_json is None:
                return False
            return await self._clear_waiting_agent_job_row(
                conn,
                job_id=job_id,
                turn_id=turn_id,
                execution_index=execution_index,
                request_id=request_id,
                waiting_request_json=waiting_request_json,
                changed_at=changed_at,
            )

    async def _matching_waiting_request_json(
        self,
        conn: aiosqlite.Connection,
        *,
        job_id: str,
        turn_id: str,
        request_id: str,
    ) -> str | None:
        """Return the current wait document only when its request id matches."""
        async with conn.execute(
            "SELECT waiting_request_json FROM jobs"
            " WHERE job_id = ? AND turn_id = ? AND status = 'waiting_human'"
            " AND wait_kind = ?",
            (job_id, turn_id, WAIT_KIND_AGENT_QUESTION),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None or not row[0]:
            return None
        try:
            payload = json.loads(row[0])
        except (TypeError, ValueError):
            return None
        if not isinstance(payload, dict) or payload.get("request_id") != request_id:
            return None
        return str(row[0])

    async def _clear_waiting_agent_job_row(
        self,
        conn: aiosqlite.Connection,
        *,
        job_id: str,
        turn_id: str,
        execution_index: int,
        request_id: str,
        waiting_request_json: str,
        changed_at: str,
    ) -> bool:
        """Clear a previously matched wait on the caller's transaction."""
        cursor = await conn.execute(
            "UPDATE jobs SET status = 'running', wait_kind = NULL,"
            " waiting_request_json = NULL, waiting_revision = NULL"
            " WHERE job_id = ? AND turn_id = ? AND status = 'waiting_human'"
            " AND wait_kind = ? AND waiting_request_json = ?",
            (job_id, turn_id, WAIT_KIND_AGENT_QUESTION, waiting_request_json),
        )
        if not cursor.rowcount:
            return False
        state = await self._load_timing_state(conn, turn_id)
        finish_instance_wait(
            state,
            job_id=job_id,
            execution_index=execution_index,
            request_id=request_id,
            at=changed_at,
        )
        await conn.execute(
            "UPDATE turns SET timing_state_json = ? WHERE turn_id = ?",
            (dump_timing_state(state), turn_id),
        )
        return True

    async def enter_waiting_agent_job(
        self,
        job_id: str,
        *,
        turn_id: str,
        execution_index: int,
        request_id: str,
        waiting_request_json: str,
        changed_at: str,
    ) -> bool:
        """The wait of an agent question: running -> waiting_human (a state guard).

        Only a job still running can enter the wait — when the agent has
        already closed by itself (the terminal state is written), it no longer
        enters the wait. Returns False when it did not enter the wait.
        """
        async with self._atomic_write() as conn:
            cursor = await conn.execute(
                "UPDATE jobs SET status = 'waiting_human', wait_kind = ?,"
                " waiting_request_json = ?, waiting_revision = ?"
                " WHERE job_id = ? AND turn_id = ? AND status = 'running'",
                (
                    WAIT_KIND_AGENT_QUESTION,
                    waiting_request_json,
                    str(uuid.uuid4()),
                    job_id,
                    turn_id,
                ),
            )
            applied = bool(cursor.rowcount)
            if applied:
                state = await self._load_timing_state(conn, turn_id)
                start_instance_wait(
                    state,
                    job_id=job_id,
                    execution_index=execution_index,
                    request_id=request_id,
                    at=changed_at,
                )
                await conn.execute(
                    "UPDATE turns SET timing_state_json = ? WHERE turn_id = ?",
                    (dump_timing_state(state), turn_id),
                )
        return applied

    async def leave_waiting_agent_job(
        self,
        job_id: str,
        *,
        turn_id: str,
        execution_index: int,
        request_id: str,
        changed_at: str,
    ) -> bool:
        """No longer waiting for a human: waiting_human -> running (a state guard).

        Used defensively on the terminate decision path (a terminate step
        never enters the wait itself; this withdraws any leftover agent
        question wait). Returns False when the job is no longer waiting
        (the agent has already closed by itself).
        """
        return await self._clear_waiting_agent_job(
            job_id,
            turn_id=turn_id,
            execution_index=execution_index,
            request_id=request_id,
            changed_at=changed_at,
        )

    async def list_job_messages(
        self, turn_id: str, job_id: str, *, role: str | None = None, origin: str | None = None
    ) -> list[dict[str, Any]]:
        """The messages attributed to a job (in ascending global id; the data source of contract extraction and human input)."""
        query = "SELECT * FROM messages WHERE turn_id = ? AND job_id = ?"
        values: list[Any] = [turn_id, job_id]
        if role is not None:
            query += " AND role = ?"
            values.append(role)
        if origin is not None:
            query += " AND origin = ?"
            values.append(origin)
        query += " ORDER BY id"
        rows = await self._fetch_all(query, values)
        return [_row_to_dict(row) for row in rows]

    async def get_job_response_text(self, turn_id: str, job_id: str) -> str | None:
        """The full final response text of a job.

        An agent step takes the final assistant message; a human step takes its
        materialized record (the attributed message with role=user,
        origin=human). None when there is neither.
        """
        messages = await self.list_job_messages(turn_id, job_id, role="assistant")
        if messages:
            return messages[-1]["content_text"]
        human_messages = await self.list_job_messages(turn_id, job_id, role="user", origin="human")
        if human_messages:
            return human_messages[-1]["content_text"]
        automatic_messages = await self.list_job_messages(
            turn_id, job_id, role="system", origin="auto_choose"
        )
        return automatic_messages[-1]["content_text"] if automatic_messages else None

    # ---- artifacts (row key (turn, name), §4.4 / §7) ----

    async def upsert_artifact(
        self,
        *,
        turn_id: str,
        session_id: str,
        name: str,
        job_id: str,
        formatted: bool,
        format_json: str | None,
        update_mode: str,
        content: str,
        created_at: str,
        consume: str = "always",
    ) -> None:
        """Write an artifact: overwrite replaces the row; append reads the old value, joins, and writes the whole back (done by the caller).

        consume is the read behavior declared by the writer (always = readable
        long-term; once = consumed by one scheduling wave). A write always
        clears the consumption marks — a fresh value is readable again even
        when the previous one was consumed (the slot is re-armed).
        """
        await self._upsert_artifact_row(
            conn=self._conn,
            turn_id=turn_id,
            session_id=session_id,
            name=name,
            job_id=job_id,
            formatted=formatted,
            format_json=format_json,
            update_mode=update_mode,
            content=content,
            created_at=created_at,
            consume=consume,
        )
        await self._commit()

    async def _upsert_artifact_row(
        self,
        *,
        conn: aiosqlite.Connection,
        turn_id: str,
        session_id: str,
        name: str,
        job_id: str | None,
        formatted: bool,
        format_json: str | None,
        update_mode: str,
        content: str,
        created_at: str,
        consume: str,
        source_turn_id: str | None = None,
    ) -> None:
        """Write one artifact row without committing."""
        if name == ORIGINAL_REQUIREMENT_ARTIFACT and job_id is not None:
            existing = await self._fetch_one(
                "SELECT job_id, source_turn_id FROM artifacts WHERE turn_id = ? AND name = ?",
                (turn_id, ORIGINAL_REQUIREMENT_ARTIFACT),
                conn=conn,
            )
            if existing is not None and existing[0] is None and existing[1] is not None:
                raise ValueError(
                    f"artifact {ORIGINAL_REQUIREMENT_ARTIFACT!r} is managed by the system"
                )
        await conn.execute(
            "INSERT INTO artifacts(turn_id, session_id, name, job_id, formatted,"
            " format_json, update_mode, content, created_at, consume, version, source_turn_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(turn_id, name) DO UPDATE SET"
            " job_id = excluded.job_id, formatted = excluded.formatted,"
            " format_json = excluded.format_json, update_mode = excluded.update_mode,"
            " content = excluded.content, consume = excluded.consume, version = excluded.version,"
            " consumed_cohort = NULL, consumed_at = NULL,"
            " source_turn_id = excluded.source_turn_id",
            (
                turn_id,
                session_id,
                name,
                job_id,
                1 if formatted else 0,
                format_json,
                update_mode,
                content,
                created_at,
                consume,
                new_ulid(),
                source_turn_id,
            ),
        )

    async def mark_artifact_consumed(
        self,
        turn_id: str,
        name: str,
        *,
        cohort: list[int | str],
        consumed_at: str,
        expected_version: str | None = None,
    ) -> bool:
        """Mark a consume=once value as consumed by the reader cohort (first consumption only).

        cohort is the JSON-serialized list of the activation ids alive at the
        first read (the reading activation itself plus the pending / running
        siblings — the parallel-wave readers). The WHERE guard keeps the
        earliest mark: same-cohort readers racing to mark write the identical
        value (idempotent), and a later cohort never overwrites an earlier one.
        """
        cursor = await self._conn.execute(
            "UPDATE artifacts SET consumed_cohort = ?, consumed_at = ?"
            " WHERE turn_id = ? AND name = ? AND consumed_cohort IS NULL"
            " AND (? IS NULL OR version = ?)",
            (json.dumps(cohort), consumed_at, turn_id, name, expected_version, expected_version),
        )
        await self._commit()
        return cursor.rowcount == 1

    async def create_sub_template_call(
        self,
        *,
        job: dict[str, Any],
        consumptions: list[dict[str, Any]],
        mapped_artifacts: list[dict[str, Any]],
        transition: dict[str, Any],
        activations: list[dict[str, Any]],
    ) -> list[int] | None:
        """Save one sub-template call and its input consumption as one transaction.

        A consume-once value must not become unavailable before the call job
        stores the assembled user input. Returning ``None`` means another
        reader claimed one of the expected artifact versions first; the
        caller must read the inputs again and retry the transaction.
        """

        class ConsumptionConflict(Exception):
            pass

        try:
            async with self._atomic_write() as txn:
                for consumption in consumptions:
                    cursor = await txn.execute(
                        "UPDATE artifacts SET consumed_cohort = ?, consumed_at = ?"
                        " WHERE turn_id = ? AND name = ? AND consumed_cohort IS NULL"
                        " AND version = ?",
                        (
                            json.dumps(consumption["cohort"]),
                            consumption["consumed_at"],
                            consumption["turn_id"],
                            consumption["name"],
                            consumption["expected_version"],
                        ),
                    )
                    if cursor.rowcount != 1:
                        raise ConsumptionConflict
                await self._insert_job_row(conn=txn, **job)
                for artifact in mapped_artifacts:
                    await self._upsert_artifact_row(conn=txn, **artifact)
                return await self._insert_transition_with_activations(
                    conn=txn,
                    activations=activations,
                    **transition,
                )
        except ConsumptionConflict:
            return None

    async def get_artifact(self, turn_id: str, name: str) -> dict[str, Any] | None:
        """Take the artifact row by (turn, name) (None when absent)."""
        row = await self._fetch_one(
            "SELECT * FROM artifacts WHERE turn_id = ? AND name = ?",
            (turn_id, name),
        )
        return _row_to_dict(row) if row is not None else None

    async def list_artifacts(self, turn_id: str) -> list[dict[str, Any]]:
        """The artifact rows of a turn (sorted by name)."""
        rows = await self._fetch_all(
            "SELECT * FROM artifacts WHERE turn_id = ? ORDER BY name", (turn_id,)
        )
        return [_row_to_dict(row) for row in rows]

    # ---- turn startup paths (current turn input delivery plan) ----

    async def list_turn_startup_paths(self, turn_id: str) -> list[dict[str, Any]]:
        """Read a turn's starting paths in their saved order."""
        rows = await self._fetch_all(
            "SELECT * FROM turn_startup_paths WHERE turn_id = ? ORDER BY path_index",
            (turn_id,),
        )
        return [_row_to_dict(row) for row in rows]

    async def split_startup_path(
        self,
        *,
        turn_id: str,
        path_index: int,
        paths: list[list[str]],
        created_at: str,
    ) -> list[int]:
        """Replace one unclaimed path with the branches created before an agent.

        The first branch keeps the existing path identity. Additional branches
        receive new path rows. Their receiving activation is recorded later,
        when each path reaches its first agent.
        """
        validate_startup_paths(paths)
        if isinstance(path_index, bool) or not isinstance(path_index, int) or path_index < 0:
            raise ValueError("startup path index must be a non-negative integer")
        async with self._atomic_write() as conn:
            async with conn.execute(
                "SELECT input_activation_id FROM turn_startup_paths"
                " WHERE turn_id = ? AND path_index = ?",
                (turn_id, path_index),
            ) as cursor:
                source = await cursor.fetchone()
            if source is None:
                raise ValueError("startup path does not exist")
            if source[0] is not None:
                raise ValueError("startup path already has an input activation")
            await conn.execute(
                "UPDATE turn_startup_paths SET path_json = ? WHERE turn_id = ? AND path_index = ?",
                (json.dumps(paths[0], ensure_ascii=False), turn_id, path_index),
            )
            results = [path_index]
            async with conn.execute(
                "SELECT COALESCE(MAX(path_index), -1) FROM turn_startup_paths WHERE turn_id = ?",
                (turn_id,),
            ) as cursor:
                next_index = int((await cursor.fetchone())[0]) + 1
            for path in paths[1:]:
                cursor = await conn.execute(
                    "INSERT INTO turn_startup_paths"
                    " (turn_id, path_index, path_json, created_at) VALUES (?, ?, ?, ?)",
                    (
                        turn_id,
                        next_index,
                        json.dumps(path, ensure_ascii=False),
                        created_at,
                    ),
                )
                results.append(next_index)
                next_index += 1
        return results

    async def set_startup_input_activation(
        self,
        *,
        turn_id: str,
        path_index: int,
        path: list[str],
        activation_id: int,
    ) -> bool:
        """Save the first agent activation selected for one starting path.

        Repeating the same value succeeds so provider retries are idempotent.
        A different activation cannot replace the first saved value.
        """
        validate_startup_paths([path])
        if isinstance(path_index, bool) or not isinstance(path_index, int) or path_index < 0:
            raise ValueError("startup path index must be a non-negative integer")
        if (
            isinstance(activation_id, bool)
            or not isinstance(activation_id, int)
            or activation_id < 1
        ):
            raise ValueError("startup input activation id must be a positive integer")
        activation = await self._fetch_one(
            "SELECT target_step_id FROM job_activations WHERE id = ? AND turn_id = ?",
            (activation_id, turn_id),
        )
        if activation is None:
            raise ValueError("startup input activation does not exist in this turn")
        if activation[0] != path[-1]:
            raise ValueError("startup input activation target must match the path's last step")
        path_json = json.dumps(path, ensure_ascii=False)
        cursor = await self._conn.execute(
            "UPDATE turn_startup_paths SET path_json = ?, input_activation_id = ?"
            " WHERE turn_id = ? AND path_index = ?"
            " AND (input_activation_id IS NULL"
            " OR (input_activation_id = ? AND path_json = ?))",
            (
                path_json,
                activation_id,
                turn_id,
                path_index,
                activation_id,
                path_json,
            ),
        )
        await self._commit()
        return cursor.rowcount == 1

    async def create_startup_job_activation(
        self,
        *,
        turn_id: str,
        seq: int,
        wave_seq: int,
        target_step_id: str,
        created_at: str,
    ) -> int:
        """Create the activation for a starting path that begins at an agent.

        A routed path already has an activation created by its preceding step.
        This method supplies the equivalent registration only when the agent
        is the first executed step and therefore has no preceding job.
        """
        cursor = await self._conn.execute(
            "INSERT INTO job_activations(turn_id, seq, wave_seq, source_job_id,"
            " target_step_id, state, created_at) VALUES (?, ?, ?, '', ?, 'pending', ?)",
            (turn_id, seq, wave_seq, target_step_id, created_at),
        )
        await self._commit()
        return int(cursor.lastrowid)

    # ---- job_transitions (transition decision audit, §7) ----

    async def insert_job_transition(
        self,
        *,
        turn_id: str,
        from_job_id: str,
        step_id: str,
        matched: int | None,
        detail_json: str,
        next_step_id: str | None,
        created_at: str,
    ) -> None:
        """Insert one transition evaluation record (audit and troubleshooting; matched=NULL when there is no hit).

        Used by test fixtures (test_resume.py creates transition audit rows);
        the runtime always goes through
        record_transition_with_activations (the transition audit and the
        activation registration in one transaction).
        """
        await self._conn.execute(
            "INSERT INTO job_transitions(turn_id, from_job_id, step_id, matched,"
            " detail_json, next_step_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (turn_id, from_job_id, step_id, matched, detail_json, next_step_id, created_at),
        )
        await self._commit()

    async def list_job_transitions_by_turn(self, turn_id: str) -> list[dict[str, Any]]:
        """The transition audit rows of a turn (in ascending id = the evaluation order)."""
        rows = await self._fetch_all(
            "SELECT * FROM job_transitions WHERE turn_id = ? ORDER BY id", (turn_id,)
        )
        return [_row_to_dict(row) for row in rows]

    async def completed_job_ids_by_turn(self, turn_id: str) -> set[str]:
        """Return job identifiers with a saved completed transition in one turn."""
        rows = await self._fetch_all(
            "SELECT from_job_id, detail_json FROM job_transitions WHERE turn_id = ?",
            (turn_id,),
        )
        completed: set[str] = set()
        for row in rows:
            try:
                detail = json.loads(row[1])
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(detail, dict) and detail.get("job_status") == "completed":
                completed.add(row[0])
        return completed

    async def has_completed_job_transition(self, turn_id: str, job_id: str) -> bool:
        """Return whether a job has a saved completed transition evaluation."""
        rows = await self._fetch_all(
            "SELECT detail_json FROM job_transitions"
            " WHERE turn_id = ? AND from_job_id = ? ORDER BY id DESC",
            (turn_id, job_id),
        )
        for row in rows:
            try:
                detail = json.loads(row[0])
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(detail, dict) and detail.get("job_status") == "completed":
                return True
        return False

    async def list_job_transitions_page(
        self, turn_id: str, limit: int, offset: int
    ) -> tuple[list[dict[str, Any]], int]:
        """The transition audit rows of a turn (in ascending id = the evaluation order, paginated), returning (the current page rows, the total).

        Used by the W8 query endpoint; the engine's internal continuation still
        uses the full-volume version list_job_transitions_by_turn.
        """
        total = (
            await self._fetch_one(
                "SELECT COUNT(*) FROM job_transitions WHERE turn_id = ?", (turn_id,)
            )
        )[0]
        rows = await self._fetch_all(
            "SELECT * FROM job_transitions WHERE turn_id = ? ORDER BY id LIMIT ? OFFSET ?",
            (turn_id, limit, offset),
        )
        return [_row_to_dict(row) for row in rows], total

    # ---- job_activations (activation registrations, orchestration join T1) ----

    async def record_transition_with_activations(
        self,
        *,
        turn_id: str,
        from_job_id: str,
        step_id: str,
        matched: int | None,
        detail_json: str,
        next_step_id: str | None,
        created_at: str,
        activations: list[dict[str, Any]],
    ) -> list[int]:
        """The transition audit row + the activation registration rows produced by this evaluation, committed in the same transaction.

        The two records are either both in or neither is in (BEGIN IMMEDIATE …
        COMMIT, a mid-way exception rolls back the whole) — eliminating the
        crash window of "the audit is written but the activation is not". Each
        item of activations contains wave_seq / source_job_id /
        target_step_id / state / created_at. Returns the id list of the
        activation registration rows (in the passed order).

        T3: multiple branches of a parallel wave may finish their evaluations at
        the same time — explicit transactions are serialized through the
        asyncio lock (a single connection, single thread; the lock only
        guarantees BEGIN/COMMIT do not nest).
        """
        conn = self._conn
        async with self._txn_lock:
            self._in_explicit_txn = True
            try:
                await conn.execute("BEGIN IMMEDIATE")
            except BaseException:
                self._in_explicit_txn = False
                raise
            try:
                ids = await self._insert_transition_with_activations(
                    conn=conn,
                    turn_id=turn_id,
                    from_job_id=from_job_id,
                    step_id=step_id,
                    matched=matched,
                    detail_json=detail_json,
                    next_step_id=next_step_id,
                    created_at=created_at,
                    activations=activations,
                )
            except BaseException:
                self._in_explicit_txn = False
                # Rolling back without an active transaction raises again — swallow it, not masking the original exception
                with contextlib.suppress(Exception):
                    await conn.execute("ROLLBACK")
                raise
            self._in_explicit_txn = False
            await conn.execute("COMMIT")
            return ids

    async def _insert_transition_with_activations(
        self,
        *,
        conn: aiosqlite.Connection,
        turn_id: str,
        from_job_id: str,
        step_id: str,
        matched: int | None,
        detail_json: str,
        next_step_id: str | None,
        created_at: str,
        activations: list[dict[str, Any]],
    ) -> list[int]:
        """Write a transition and its activation rows without committing."""
        await conn.execute(
            "INSERT INTO job_transitions(turn_id, from_job_id, step_id, matched,"
            " detail_json, next_step_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (turn_id, from_job_id, step_id, matched, detail_json, next_step_id, created_at),
        )
        async with conn.execute(
            "SELECT session_id FROM turns WHERE turn_id = ?", (turn_id,)
        ) as cursor:
            turn = await cursor.fetchone()
        ids: list[int] = []
        for act in activations:
            conversation = None
            if act.get("history_key") is not None:
                conversation = await self._resolve_conversation(
                    turn[0],
                    act["history_key"],
                    act["conversation_default"],
                    new=act.get("conversation_mode") == "new",
                    conn=conn,
                )
            cursor = await conn.execute(
                "INSERT INTO job_activations(turn_id, seq, wave_seq, source_job_id,"
                " target_step_id, state, created_at, conversation) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    turn_id,
                    act["seq"],
                    act["wave_seq"],
                    act["source_job_id"],
                    act["target_step_id"],
                    act["state"],
                    act["created_at"],
                    conversation,
                ),
            )
            ids.append(cursor.lastrowid)
        return ids

    async def _resolve_conversation(
        self,
        session_id: str,
        history_key: str,
        default: str,
        *,
        new: bool = False,
        conn: aiosqlite.Connection | None = None,
    ) -> str:
        """Resolve a history while the caller holds the write transaction lock."""
        target = conn or self._conn
        # single worker-thread call even on the main-connection path: with the
        # multi-round-trip read, a write of another coroutine could queue ahead
        # of the statement reset and report `database is locked` (Issue #328)
        row = await self._fetch_one(
            "SELECT conversation FROM conversation_heads WHERE session_id = ? AND history_key = ?",
            (session_id, history_key),
            conn=target,
        )
        conversation = "cv_" + new_ulid().lower() if new else row[0] if row else default
        await target.execute(
            "INSERT INTO conversation_heads(session_id, history_key, conversation) VALUES (?, ?, ?)"
            " ON CONFLICT(session_id, history_key) DO UPDATE SET conversation=excluded.conversation",
            (session_id, history_key, conversation),
        )
        return conversation

    async def reuse_conversation(self, session_id: str, history_key: str, default: str) -> str:
        """Choose the current history for an entry without an incoming rule.

        Example: ``await store.reuse_conversation(session_id, "coding", "coding")``.
        """
        async with self._txn_lock:
            conversation = await self._resolve_conversation(session_id, history_key, default)
            await self._commit()
            return conversation

    async def activation_conversation(self, activation_id: int) -> str | None:
        """Read a history chosen with the transition's activation registration."""
        row = await self._fetch_one(
            "SELECT conversation FROM job_activations WHERE id = ?", (activation_id,)
        )
        return row[0] if row else None

    async def save_sub_template_history(
        self, session_id: str, anchor: str, namespace: str, conversation: str
    ) -> None:
        """Persist the history used by a call so recovery keeps that choice."""
        await self._conn.execute(
            "INSERT OR IGNORE INTO sub_template_histories(session_id, anchor_turn_id, namespace, conversation) VALUES (?, ?, ?, ?)",
            (session_id, anchor, namespace, conversation),
        )
        await self._commit()

    async def sub_template_histories(self, session_id: str, anchor: str) -> dict[str, str]:
        """Read the immutable history choices of calls in a continuation chain."""
        return {
            row[0]: row[1]
            for row in await self._fetch_all(
                "SELECT namespace, conversation FROM sub_template_histories WHERE session_id = ? AND anchor_turn_id = ?",
                (session_id, anchor),
            )
        }

    async def list_job_activations_by_turn(self, turn_id: str) -> list[dict[str, Any]]:
        """The activation registration rows of a turn (in ascending seq = the registration order)."""
        rows = await self._fetch_all(
            "SELECT * FROM job_activations WHERE turn_id = ? ORDER BY seq", (turn_id,)
        )
        return [_row_to_dict(row) for row in rows]

    async def count_activations_to_step(self, turn_ids: list[str], step_id: str) -> int:
        """Count durable entries into a step across a continuation chain.

        Example: ``await store.count_activations_to_step([turn_id], "each")``.
        """
        if not turn_ids:
            return 0
        placeholders = ", ".join("?" for _ in turn_ids)
        row = await self._fetch_one(
            f"SELECT COUNT(*) FROM job_activations WHERE turn_id IN ({placeholders})"
            " AND target_step_id = ?",
            (*turn_ids, step_id),
        )
        return int(row[0]) if row is not None else 0

    async def update_job_activation_state(self, activation_id: int, state: str) -> None:
        """Update the state of an activation registration (pending -> entered; voided in use since T2)."""
        await self._conn.execute(
            "UPDATE job_activations SET state = ? WHERE id = ?", (state, activation_id)
        )
        await self._commit()

    # ---- events ----

    async def insert_event(
        self,
        *,
        event_id: str,
        turn_id: str,
        session_id: str,
        event: str,
        ts: str,
        payload: dict,
        job_id: str | None = None,
        step_id: str | None = None,
    ) -> bool:
        """Deduplicated event write: the event_id unique constraint is the backstop. Returns False when duplicate (silently dropped).

        step_id: explicit step attribution (podium-generated turn-level events pass
        None); when not given, it is derived from the job's step (a baton event
        carries job_id, and the event belongs to the step that job executes).
        """
        cursor = await self._conn.execute(
            "INSERT INTO events(event_id, turn_id, session_id, event, ts,"
            " payload_json, job_id, step_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?,"
            "  COALESCE(?, (SELECT step_id FROM jobs WHERE job_id = ?)))"
            " ON CONFLICT(event_id) DO NOTHING",
            (
                event_id,
                turn_id,
                session_id,
                event,
                ts,
                json.dumps(payload, ensure_ascii=False),
                job_id,
                step_id,
                job_id,
            ),
        )
        await self._commit()
        return cursor.rowcount > 0

    async def delete_turn_tool_intermediate_rows(
        self, turn_id: str, *, conn: aiosqlite.Connection | None = None
    ) -> int:
        """Delete a turn's superseded tool_call patches, returning the removed row count.

        Called at the turn terminal-state write (Issue #331): every patch
        lands as its own row with a full payload copy, while the snapshot
        fold reads only the last patch per tool_call_id, so the superseded
        rows have no reader and a long-lived database accumulated about 1GB
        of them. The rows stay while the turn runs — a resend dedupes by
        event_id, and a pruned row would be re-inserted by that resend — so
        the prune happens once at the terminal-state write, next to the
        chunk deletion. The fold combines the first patch's ts into
        started_at and real reports may lack that field, so the kept last
        patch is backfilled with the first patch's ts when it lacks
        started_at and the snapshot output stays identical to the pre-prune
        fold.

        conn: run on the given transaction connection (the caller's atomic
        group commits the deletions); the main connection is used and
        committed by default.
        """
        conn = conn if conn is not None else self._conn
        rows = await self._fetch_all(
            "SELECT seq, event_id, ts, payload_json FROM events"
            " WHERE turn_id = ? AND event = 'tool_call' ORDER BY seq",
            (turn_id,),
            conn=conn,
        )
        if not rows:
            return 0
        kept_ids: list[str] = []
        groups: dict[str, list[Any]] = {}
        for row in rows:
            try:
                data = json.loads(row["payload_json"]).get("data")
            except (TypeError, ValueError):
                data = None
            tool_call_id = data.get("tool_call_id") if isinstance(data, dict) else None
            if not isinstance(tool_call_id, str) or not tool_call_id:
                # a patch without a usable tool_call_id is a fold passthrough row: keep it
                kept_ids.append(str(row["event_id"]))
                continue
            groups.setdefault(tool_call_id, []).append(row)
        backfills: list[tuple[str, str, dict, dict]] = []
        for call_rows in groups.values():
            kept_ids.append(str(call_rows[-1]["event_id"]))
            last_payload = json.loads(call_rows[-1]["payload_json"])
            last_data = last_payload.get("data")
            if (
                isinstance(last_data, dict)
                and len(call_rows) > 1
                and not last_data.get("started_at")
            ):
                backfills.append(
                    (call_rows[0]["ts"], str(call_rows[-1]["event_id"]), last_payload, last_data)
                )
        for first_ts, event_id, last_payload, last_data in backfills:
            merged = {**last_payload, "data": {**last_data, "started_at": first_ts}}
            await conn.execute(
                "UPDATE events SET payload_json = ? WHERE event_id = ?",
                (json.dumps(merged, ensure_ascii=False), event_id),
            )
        kept_set = set(kept_ids)
        delete_ids = [str(row["event_id"]) for row in rows if str(row["event_id"]) not in kept_set]
        removed = 0
        for start in range(0, len(delete_ids), 400):
            batch = delete_ids[start : start + 400]
            placeholders = ",".join("?" * len(batch))
            cursor = await conn.execute(
                f"DELETE FROM events WHERE event_id IN ({placeholders})", batch
            )
            removed += cursor.rowcount or 0
        if conn is self._conn:
            await self._commit()
        return removed

    async def insert_events_batch(
        self,
        rows: list[dict[str, Any]],
        *,
        execution_index: int | None = None,
    ) -> list[bool]:
        """Batch deduplicated event write: multiple frames commit in one transaction; returns per-row first-write flags.

        The companion of the ingestion decoupling (internal/ingest.py): the read loop
        only enqueues, and the consumer coroutine commits the backlog of frames in
        one transaction—per-frame latency no longer pays the transaction machinery
        and disk sync N times. Each row's semantics are exactly the same as
        insert_event (event_id unique constraint, IntegrityError = duplicate);
        when a commit fails, the whole batch is rolled back and raised, and the
        caller drops the connection: after baton reconnects it resends the whole
        set, and deduplication fills in the gaps.
        """
        if not rows:
            return []
        flags: list[bool] = []
        timing_state: dict[str, Any] | None = None
        timing_turn_id: str | None = None
        timing_changed = False
        conn = self._conn

        async with self._txn_lock:
            self._in_explicit_txn = True
            try:
                await conn.execute("BEGIN IMMEDIATE")
            except BaseException:
                self._in_explicit_txn = False
                raise
            try:
                for row in rows:
                    cursor = await conn.execute(
                        "INSERT INTO events(event_id, turn_id, session_id, event, ts,"
                        " payload_json, job_id, step_id)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?,"
                        "  COALESCE(?, (SELECT step_id FROM jobs WHERE job_id = ?)))"
                        " ON CONFLICT(event_id) DO NOTHING",
                        (
                            row["event_id"],
                            row["turn_id"],
                            row["session_id"],
                            row["event"],
                            row["ts"],
                            json.dumps(row["payload"], ensure_ascii=False),
                            row.get("job_id"),
                            row.get("step_id"),
                            row.get("job_id"),
                        ),
                    )
                    inserted = cursor.rowcount > 0
                    flags.append(inserted)
                    if inserted and execution_index is not None and row.get("job_id") is not None:
                        payload = row.get("payload")
                        data = (
                            payload.get("data")
                            if isinstance(payload, dict) and isinstance(payload.get("data"), dict)
                            else {}
                        )
                        if row.get("event") == "tool_call":
                            tool_call_id = data.get("tool_call_id")
                            status = data.get("status")
                            if (
                                isinstance(tool_call_id, str)
                                and tool_call_id
                                and status
                                in {
                                    "in_progress",
                                    "completed",
                                    "failed",
                                    "cancelled",
                                    "declined",
                                }
                            ):
                                row_turn_id = str(row["turn_id"])
                                if timing_turn_id is not None and timing_turn_id != row_turn_id:
                                    raise ValueError(
                                        "one event batch cannot update timing for multiple turns"
                                    )
                                if timing_state is None:
                                    timing_state = await self._load_timing_state(conn, row_turn_id)
                                    timing_turn_id = row_turn_id
                                subagent = payload.get("subagent")
                                if not isinstance(subagent, str):
                                    subagent = None
                                transition = start_tool if status == "in_progress" else finish_tool
                                transition(
                                    timing_state,
                                    job_id=str(row["job_id"]),
                                    execution_index=execution_index,
                                    subagent=subagent,
                                    tool_call_id=tool_call_id,
                                    at=str(row["timing_at"]),
                                )
                                timing_changed = True
                if timing_changed and timing_state is not None and timing_turn_id is not None:
                    await conn.execute(
                        "UPDATE turns SET timing_state_json = ? WHERE turn_id = ?",
                        (dump_timing_state(timing_state), timing_turn_id),
                    )
                await conn.execute("COMMIT")
            except BaseException:
                await conn.execute("ROLLBACK")
                raise
            finally:
                self._in_explicit_txn = False
        return flags

    async def delete_events_by_ids(self, event_ids: list[str]) -> int:
        """Delete events by ids."""
        if not event_ids:
            return 0
        total = 0
        for start in range(0, len(event_ids), 400):
            batch = event_ids[start : start + 400]
            placeholders = ",".join("?" * len(batch))
            cursor = await self._conn.execute(
                f"DELETE FROM events WHERE event_id IN ({placeholders})", batch
            )
            total += cursor.rowcount
        await self._commit()
        return total

    async def delete_turn_chunk_events(self, turn_id: str) -> int:
        """Delete the message_chunk events of one turn, returning the number of removed rows.

        The aggregated content of every chunk lives in the messages table, and
        the only chunk reader (the recent-chunks endpoint behind the frontend's
        reconnect rebuild) covers the running turn — once the turn reaches a
        terminal state its chunk rows have no reader left, so the turn
        managers remove them at terminal-state writes (Issue #331: the event
        history otherwise grows without bound).
        """
        cursor = await self._conn.execute(
            "DELETE FROM events WHERE turn_id = ? AND event = 'message_chunk'", (turn_id,)
        )
        await self._commit()
        return cursor.rowcount or 0

    async def get_events(self, turn_id: str) -> list[dict[str, Any]]:
        """Take all raw events of a turn in arrival order (seq) (for tests and troubleshooting)."""
        rows = await self._fetch_all(
            "SELECT * FROM events WHERE turn_id = ? ORDER BY seq", (turn_id,)
        )
        return [_row_to_dict(row) for row in rows]

    async def list_events(
        self,
        turn_id: str,
        *,
        after_seq: int = 0,
        limit: int,
    ) -> list[dict[str, Any]]:
        """List events."""
        sql = "SELECT * FROM events WHERE turn_id = ? AND seq > ? ORDER BY seq LIMIT ?"
        rows = await self._fetch_all(sql, (turn_id, after_seq, limit))
        return [_row_to_dict(row) for row in rows]

    async def list_recent_message_chunks(
        self,
        turn_id: str,
        *,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Return the newest message chunks in ascending event order."""
        sql = """
            SELECT * FROM (
                SELECT * FROM events
                WHERE turn_id = ? AND event = 'message_chunk'
                ORDER BY seq DESC
                LIMIT ?
            )
            ORDER BY seq
        """
        rows = await self._fetch_all(sql, (turn_id, limit))
        return [_row_to_dict(row) for row in rows]

    async def list_message_chunk_identities(self, turn_id: str) -> list[dict[str, Any]]:
        """Return each message identity that has at least one stored chunk.

        A terminal turn's chunk rows are deleted at the terminal-state write
        (Issue #331), so its identities are derived from the aggregated
        messages rows instead: every assistant/reasoning row of the turn
        marks a message whose content reached the messages table. A running
        turn keeps the chunk-row derivation, because an in-flight message is
        visible there before its aggregation row exists.

        The identity fields map one to one between the two sources: the
        aggregator feeds message_id / role / subagent from the same chunk
        frame fields, job_id is the same in-flight job on both sides, and
        messages.synthetic_message_id is the passthrough of the chunk
        data.synthetic_message_id flag (the aggregator keeps the first
        chunk's value), so the two derivations name the same messages.
        """
        status_row = await self._fetch_one("SELECT status FROM turns WHERE turn_id = ?", (turn_id,))
        if status_row is not None and status_row[0] in TERMINAL_STATUSES:
            placeholders = ", ".join("?" for _ in _CHUNK_IDENTITY_ROLES)
            rows = await self._fetch_all(
                "SELECT id AS first_seq, job_id, message_id, role, subagent"
                f" FROM messages WHERE turn_id = ? AND role IN ({placeholders})"
                " ORDER BY id",
                (turn_id, *_CHUNK_IDENTITY_ROLES),
            )
            return [_row_to_dict(row) for row in rows]
        sql = """
            SELECT
                MIN(seq) AS first_seq,
                job_id,
                json_extract(payload_json, '$.data.message_id') AS message_id,
                json_extract(payload_json, '$.data.role') AS role,
                json_extract(payload_json, '$.subagent') AS subagent
            FROM events
            WHERE turn_id = ?
              AND event = 'message_chunk'
              AND json_type(payload_json, '$.data.message_id') = 'text'
              AND json_extract(payload_json, '$.data.role') IN ('assistant', 'reasoning')
            GROUP BY job_id, message_id, role, subagent
            ORDER BY first_seq
        """
        rows = await self._fetch_all(sql, (turn_id,))
        return [_row_to_dict(row) for row in rows]

    async def turn_snapshot_rows(self, turn_id: str) -> list[dict[str, Any]]:
        """Turn snapshot rows."""
        sql = "SELECT * FROM events WHERE turn_id = ? AND event != 'message_chunk' ORDER BY seq"
        rows = await self._fetch_all(sql, (turn_id,))
        return _fold_event_rows([_row_to_dict(row) for row in rows])

    async def insert_podium_event(
        self,
        *,
        turn_id: str,
        session_id: str,
        event: str,
        data: dict,
        job_id: str | None = None,
        step_id: str | None = None,
        ts: str | None = None,
    ) -> dict | None:
        """Insert podium event."""
        event_id = new_ulid()
        ts = ts or now_ts()
        envelope = {
            "frame": "event",
            "protocol": 1,
            "event": event,
            "event_id": event_id,
            "ts": ts,
            "session_id": session_id,
            "data": data,
        }
        inserted = await self.insert_event(
            event_id=event_id,
            turn_id=turn_id,
            session_id=session_id,
            event=event,
            ts=ts,
            payload=envelope,
            job_id=job_id,
            step_id=step_id,
        )
        return envelope if inserted else None

    # ---- messages / tool calls (read by the S2 history endpoints; the user prompt lands at publish) ----

    async def insert_message(
        self,
        *,
        turn_id: str,
        session_id: str,
        message_id: str,
        role: str,
        origin: str,
        content_blocks: list[dict],
        content_text: str,
        started_at: str,
        subagent: str | None = None,
        synthetic: bool = False,
        ended_at: str | None = None,
        job_id: str | None = None,
        request_id: str | None = None,
    ) -> int:
        """Insert a message row (user prompt: origin=podium; aggregation close: origin=agent).

        Returns the message row id (the primary key of the pushed frame /
        history entry).

        Merge defense for a second close of the same key (Issue #51): with
        zcode's interleaved output, a reconnect replay / a buffer key switch
        can close the same (message_id, role, subagent, job_id) twice, and the
        unique index would raise an exception and interrupt the event
        handling. Here a unique conflict no longer raises: the row of the same
        key is read out, the content blocks are appended and the texts are
        concatenated (ended_at is refreshed by the new close), and the
        existing row id is returned.
        """
        row_id = await self._insert_message_row(
            self._conn,
            turn_id=turn_id,
            session_id=session_id,
            message_id=message_id,
            role=role,
            origin=origin,
            content_blocks=content_blocks,
            content_text=content_text,
            started_at=started_at,
            subagent=subagent,
            synthetic=synthetic,
            ended_at=ended_at,
            job_id=job_id,
            request_id=request_id,
        )
        await self._commit()
        return row_id

    async def _insert_message_row(
        self,
        conn: aiosqlite.Connection,
        *,
        turn_id: str,
        session_id: str,
        message_id: str,
        role: str,
        origin: str,
        content_blocks: list[dict],
        content_text: str,
        started_at: str,
        subagent: str | None = None,
        synthetic: bool = False,
        ended_at: str | None = None,
        job_id: str | None = None,
        request_id: str | None = None,
    ) -> int:
        """Insert or merge one message row on the caller's connection."""
        params = (
            turn_id,
            session_id,
            message_id,
            role,
            subagent,
            origin,
            json.dumps(content_blocks, ensure_ascii=False),
            content_text,
            1 if synthetic else 0,
            started_at,
            ended_at,
            job_id,
            request_id,
        )
        try:
            cursor = await conn.execute(
                "INSERT INTO messages(turn_id, session_id, message_id, role, subagent, origin,"
                " content_json, content_text, synthetic_message_id, started_at, ended_at, job_id,"
                " request_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                params,
            )
            return int(cursor.lastrowid or 0)
        except aiosqlite.IntegrityError:
            row = await self._fetch_one(
                "SELECT id, content_json, content_text FROM messages"
                " WHERE turn_id = ? AND message_id = ? AND role = ?"
                " AND ifnull(subagent, '') = ifnull(?, '')"
                " AND ifnull(job_id, '') = ifnull(?, '')",
                (turn_id, message_id, role, subagent, job_id),
                conn=conn,
            )
            if row is None:
                raise
            existing_blocks = json.loads(row[1]) if row[1] else []
            existing_text = row[2] or ""
            await conn.execute(
                "UPDATE messages SET content_json = ?, content_text = ?,"
                " ended_at = COALESCE(?, ended_at), request_id = COALESCE(?, request_id)"
                " WHERE id = ?",
                (
                    json.dumps(existing_blocks + list(content_blocks), ensure_ascii=False),
                    existing_text + content_text,
                    ended_at,
                    request_id,
                    int(row[0]),
                ),
            )
            return int(row[0])

    async def get_message(self, row_id: int) -> dict[str, Any] | None:
        """Take the message row by primary key id (None when absent; used for the pushed frame payload)."""
        row = await self._fetch_one("SELECT * FROM messages WHERE id = ?", (row_id,))
        return _row_to_dict(row) if row is not None else None

    async def list_messages_by_turn(
        self, turn_id: str, limit: int, offset: int
    ) -> tuple[list[dict[str, Any]], int]:
        """The messages of a turn (in ascending global id, paginated), returning (the current page rows, the total)."""
        total = (
            await self._fetch_one("SELECT COUNT(*) FROM messages WHERE turn_id = ?", (turn_id,))
        )[0]
        rows = await self._fetch_all(
            "SELECT * FROM messages WHERE turn_id = ? ORDER BY id LIMIT ? OFFSET ?",
            (turn_id, limit, offset),
        )
        return [_row_to_dict(row) for row in rows], total

    async def list_messages_by_session(
        self, session_id: str, limit: int, offset: int
    ) -> tuple[list[dict[str, Any]], int]:
        """The full history of a session (sorted by message id across turns, paginated), returning (the current page rows, the total)."""
        total = (
            await self._fetch_one(
                "SELECT COUNT(*) FROM messages WHERE session_id = ?", (session_id,)
            )
        )[0]
        rows = await self._fetch_all(
            "SELECT * FROM messages WHERE session_id = ? ORDER BY id LIMIT ? OFFSET ?",
            (session_id, limit, offset),
        )
        return [_row_to_dict(row) for row in rows], total

    # ---- statistics data read by GET /api/stats; api/stats.py computes the response ----

    async def stats_turn_rows(self, since: str) -> list[dict[str, Any]]:
        """Return live and archived task rows needed by statistics.

        Live provider usage is derived from jobs because a task may use more
        than one provider. Archived tasks read the provider summary saved when
        their session was deleted.
        """
        live_rows: dict[str, dict[str, Any]] = {}
        jobs_by_turn: dict[str, list[dict[str, Any]]] = {}
        archived_rows: list[dict[str, Any]] = []
        rows = await self._fetch_all(
            "SELECT 0, t.turn_id, t.created_at, t.status, t.provider, t.usage_json,"
            " t.timing_json, NULL, j.job_id, j.kind, j.step_type, j.provider,"
            " j.usage_json FROM turns t LEFT JOIN jobs j ON j.turn_id = t.turn_id"
            " WHERE t.created_at >= ?"
            " UNION ALL"
            " SELECT 1, CAST(a.rowid AS TEXT), a.created_at, a.status, a.provider,"
            " a.usage_json, a.timing_json, a.provider_usage_json, NULL, NULL, NULL,"
            " NULL, NULL FROM stats_turns_archive a WHERE a.created_at >= ?",
            (since, since),
        )
        for row in rows:
            if row[0]:
                archived_rows.append(
                    {
                        "created_at": row[2],
                        "status": row[3],
                        "provider": row[4],
                        "usage_json": row[5],
                        "timing_json": row[6],
                        "provider_usage_json": row[7],
                    }
                )
                continue
            turn_id = str(row[1])
            live_rows.setdefault(
                turn_id,
                {
                    "created_at": row[2],
                    "status": row[3],
                    "provider": row[4],
                    "usage_json": row[5],
                    "timing_json": row[6],
                },
            )
            if row[8] is not None:
                jobs_by_turn.setdefault(turn_id, []).append(
                    {
                        "job_id": row[8],
                        "kind": row[9],
                        "step_type": row[10],
                        "provider": row[11],
                        "usage_json": row[12],
                    }
                )

        for turn_id, row in live_rows.items():
            row["provider_usage_json"] = json.dumps(
                list(summarize_saved_provider_usage(jobs_by_turn.get(turn_id, []))),
                ensure_ascii=False,
                separators=(",", ":"),
            )
        return [*live_rows.values(), *archived_rows]

    async def stats_job_rows(self, since: str) -> list[dict[str, Any]]:
        """Job rows for statistics (created_at >= since, for the 7-day window): only the kind / created_at columns are taken.

        Reads live jobs UNION ALL the archive of deleted sessions (same stats
        survival rule as stats_turns_rows).
        """
        return [
            {"kind": row[0], "created_at": row[1]}
            for row in await self._fetch_all(
                "SELECT kind, created_at FROM ("
                " SELECT kind, created_at FROM jobs"
                " UNION ALL"
                " SELECT kind, created_at FROM stats_jobs_archive"
                ") WHERE created_at >= ?",
                (since,),
            )
        ]

    async def stats_session_snapshot(self) -> dict[str, int]:
        """The in-flight state snapshot of sessions (at the current moment, no window).

        total = the number of session table rows; active = the number of
        sessions with an in-flight turn (pending / running); waiting = the
        number of sessions with an in-flight turn and any job in
        waiting_human (a non-empty wait_kind) (waiting is a subset of active).
        """
        total = (await self._fetch_one("SELECT COUNT(*) FROM sessions"))[0]
        active = (
            await self._fetch_one(
                "SELECT COUNT(DISTINCT session_id) FROM turns WHERE status IN (?, ?)",
                NONTERMINAL_STATUSES,
            )
        )[0]
        waiting = (
            await self._fetch_one(
                "SELECT COUNT(DISTINCT t.session_id) FROM turns t"
                " WHERE t.status IN (?, ?) AND EXISTS ("
                " SELECT 1 FROM jobs j WHERE j.turn_id = t.turn_id"
                " AND j.status = 'waiting_human' AND j.wait_kind IS NOT NULL)",
                NONTERMINAL_STATUSES,
            )
        )[0]
        return {"total": total, "active": active, "waiting": waiting}

    # ---- metadata cache (S5: provider metadata collection landing, §7.1) ----

    async def get_fresh_metadata_snapshot(
        self, cache_key: str, *, ttl: int, now: str
    ) -> dict[str, Any] | None:
        """Read the cache: within the TTL, returns the payload (already parsed); None when absent / expired."""
        row = await self._fetch_one(
            "SELECT payload_json, collected_at FROM metadata_snapshots WHERE cache_key = ?",
            (cache_key,),
        )
        if row is None:
            return None
        collected_at = _parse_iso_ts(row[1])
        now_dt = _parse_iso_ts(now)
        if (now_dt - collected_at).total_seconds() > ttl:
            return None
        return json.loads(row[0])

    async def upsert_metadata_snapshots(self, rows: list[dict[str, Any]]) -> None:
        """Batch overwrite the cache rows (per-entry rows + the baton version row, §7.3)."""
        for row in rows:
            await self._conn.execute(
                "INSERT INTO metadata_snapshots(cache_key, provider, workdir, payload_json,"
                " collected_at) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(cache_key) DO UPDATE SET"
                " provider = excluded.provider, workdir = excluded.workdir,"
                " payload_json = excluded.payload_json, collected_at = excluded.collected_at",
                (
                    row["cache_key"],
                    row["provider"],
                    row["workdir"],
                    json.dumps(row["payload"], ensure_ascii=False),
                    row["collected_at"],
                ),
            )
        await self._commit()

    async def latest_metadata_entries(self) -> list[tuple[str, dict[str, Any], str]]:
        """The latest row of every provider (name, parsed payload, collected_at), sorted by name.

        The assembled full-volume read (Issue #184): unlike get_fresh_metadata_snapshot there is
        no TTL filter — stale rows are returned too (stale-while-revalidate; the refresher keeps
        them fresh in the background). The full-volume row (cache_key='') and the baton version
        row (provider='') are both excluded by the provider != '' filter.
        """
        rows = await self._fetch_all(
            "SELECT provider, payload_json, collected_at FROM metadata_snapshots"
            " WHERE provider != ''"
            " AND collected_at = (SELECT MAX(collected_at) FROM metadata_snapshots s2"
            "     WHERE s2.provider = metadata_snapshots.provider)"
            " ORDER BY provider"
        )
        return [(row[0], json.loads(row[1]), row[2]) for row in rows]

    async def get_metadata_baton_version(self) -> str | None:
        """The baton version recorded by the latest collection (None when never collected)."""
        row = await self._fetch_one(
            "SELECT payload_json FROM metadata_snapshots WHERE cache_key = ?",
            (VERSION_CACHE_KEY,),
        )
        if row is None:
            return None
        version = json.loads(row[0]).get("baton_version")
        return version if isinstance(version, str) else None

    async def delete_full_metadata_row(self) -> None:
        """Drop the legacy full-volume row (cache_key='').

        The assembled read (Issue #184) builds the envelope from the per-provider rows, so the
        full-volume row is retired; its payload would go stale in place. Called once at startup
        (idempotent). The baton version row and the per-provider rows are untouched.
        """
        await self._conn.execute("DELETE FROM metadata_snapshots WHERE cache_key = ''")
        await self._commit()

    async def list_provider_summaries(self) -> list[dict[str, Any]]:
        """The provider list summary (take the latest row per provider, sorted by name; §8.3 lightweight endpoint)."""
        rows = await self._fetch_all(
            "SELECT provider, payload_json, collected_at FROM metadata_snapshots"
            " WHERE provider != ''"
            " AND collected_at = (SELECT MAX(collected_at) FROM metadata_snapshots s2"
            "     WHERE s2.provider = metadata_snapshots.provider)"
            " ORDER BY provider"
        )
        return [
            {
                "provider": row[0],
                "ok": bool(json.loads(row[1]).get("ok")),
                "collected_at": row[2],
            }
            for row in rows
        ]

    # ---- templates (orchestration definitions; the database is the authoritative source; §4.5 / §7) ----

    async def insert_template(
        self, *, name: str, body_json: str, created_at: str, updated_at: str
    ) -> None:
        """Insert a template row (a duplicate name is rejected by the primary key constraint, the caller checks duplicates first)."""
        await self._conn.execute(
            "INSERT INTO templates(name, body_json, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (name, body_json, created_at, updated_at),
        )
        await self._commit()

    async def get_template(self, name: str) -> dict[str, Any] | None:
        """Take the template row by name (None when absent)."""
        row = await self._fetch_one("SELECT * FROM templates WHERE name = ?", (name,))
        return _row_to_dict(row) if row is not None else None

    async def get_template_with_canvas(self, name: str) -> dict[str, Any] | None:
        """Read a template body and canvas from one SQLite statement."""
        row = await self._fetch_one(
            "SELECT t.*, c.canvas_json FROM templates AS t"
            " LEFT JOIN template_canvas AS c ON c.name = t.name WHERE t.name = ?",
            (name,),
        )
        return _row_to_dict(row) if row is not None else None

    async def list_templates(self, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
        """The template list (sorted by name, paginated), returning (the current page rows, the total)."""
        total = (await self._fetch_one("SELECT COUNT(*) FROM templates"))[0]
        rows = await self._fetch_all(
            "SELECT * FROM templates ORDER BY name LIMIT ? OFFSET ?", (limit, offset)
        )
        return [_row_to_dict(row) for row in rows], total

    async def update_template(self, *, name: str, body_json: str, updated_at: str) -> bool:
        """Overwrite-update a template (False when the row does not exist)."""
        cursor = await self._conn.execute(
            "UPDATE templates SET body_json = ?, updated_at = ? WHERE name = ?",
            (body_json, updated_at, name),
        )
        await self._commit()
        return bool(cursor.rowcount)

    async def delete_template(self, name: str) -> bool:
        """Delete a template (False when the row does not exist); the canvas record goes in the same transaction."""
        cursor = await self._conn.execute("DELETE FROM templates WHERE name = ?", (name,))
        await self._conn.execute("DELETE FROM template_canvas WHERE name = ?", (name,))
        await self._commit()
        return bool(cursor.rowcount)

    async def load_all_template_bodies(self) -> dict[str, dict[str, Any]]:
        """Every stored template body parsed by name (the write-time parent revalidation reads this)."""
        bodies: dict[str, dict[str, Any]] = {}
        rows = await self._fetch_all("SELECT name, body_json FROM templates")
        for row in rows:
            try:
                body = json.loads(row[1])
            except (TypeError, ValueError):
                continue
            if isinstance(body, dict):
                bodies[str(row[0])] = body
        return bodies

    async def migrate_human_input_prompts(self, *, updated_at: str) -> list[str]:
        """Convert valid legacy Human follow-up declarations in one transaction.

        Rows that cannot be converted remain byte-for-byte unchanged and are
        returned to the caller for a startup warning. The meta marker and all
        converted rows commit together, so an interrupted startup retries the
        complete operation.
        """
        marker = "human_input_prompts_migrated"
        skipped: list[str] = []
        async with self._atomic_write() as conn:
            async with conn.execute("SELECT value FROM meta WHERE key = ?", (marker,)) as cursor:
                if await cursor.fetchone() is not None:
                    return []
            async with conn.execute(
                "SELECT name, body_json FROM templates ORDER BY name"
            ) as cursor:
                rows = await cursor.fetchall()
            for name, body_json in rows:
                try:
                    body = json.loads(body_json)
                except (TypeError, ValueError):
                    skipped.append(str(name))
                    continue
                if not isinstance(body, dict) or not isinstance(body.get("steps"), dict):
                    skipped.append(str(name))
                    continue
                changed = False
                invalid = False
                for step in body["steps"].values():
                    if not isinstance(step, dict) or step.get("type") != "human":
                        continue
                    values = step.get("input_values")
                    prompt = step.get("input_config")
                    if values is None and prompt is None:
                        continue
                    if "input_prompts" in step:
                        invalid = True
                        continue
                    enum_outputs = [
                        output
                        for output in step.get("outputs") or []
                        if isinstance(output, dict)
                        and isinstance(output.get("format"), dict)
                        and output["format"].get("type") == "enum"
                    ]
                    if len(enum_outputs) != 1:
                        invalid = True
                        continue
                    if (
                        not isinstance(values, list)
                        or not values
                        or any(not isinstance(value, str) for value in values)
                        or len(set(values)) != len(values)
                        or not isinstance(prompt, str)
                        or not prompt.strip()
                    ):
                        invalid = True
                        continue
                    enum_entry = first_enum_entry(step)
                    enum_values = (
                        enum_entry.get("format", {}).get("values", [])
                        if isinstance(enum_entry, dict)
                        else []
                    )
                    if any(value not in enum_values for value in values):
                        invalid = True
                        continue
                    step["input_prompts"] = {value: prompt for value in values}
                    step.pop("input_values", None)
                    step.pop("input_config", None)
                    changed = True
                if invalid:
                    skipped.append(str(name))
                    continue
                if changed:
                    await conn.execute(
                        "UPDATE templates SET body_json = ?, updated_at = ? WHERE name = ?",
                        (json.dumps(body, ensure_ascii=False), updated_at, name),
                    )
            await conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, '1')",
                (marker,),
            )
        return skipped

    async def save_template_atomic(
        self,
        *,
        original_name: str | None,
        original: dict[str, Any] | None,
        body: dict[str, Any],
        canvas: dict[str, Any] | None,
        request_id: str,
        request_fingerprint: str,
        updated_at: str,
        agent_ids_by_provider: dict[str, list[str]] | None = None,
        expected_revision: str | None = None,
        preserve_canvas: bool = False,
    ) -> dict[str, Any]:
        """Create, update, or rename a template and its canvas atomically.

        Existing REST callers compare ``original`` with the stored content.
        Revision-based callers instead pass ``expected_revision`` and may set
        ``preserve_canvas`` so a body-only edit keeps the canvas read by this
        transaction.
        """
        from podium.conductor.templates import validate_template_issue_report

        target_name = body.get("name")
        async with self._atomic_write() as conn:
            async with conn.execute(
                "SELECT operation, request_fingerprint, result_name, result_json"
                " FROM template_write_operations WHERE request_id = ?",
                (request_id,),
            ) as cursor:
                operation_row = await cursor.fetchone()
            if operation_row is not None:
                if operation_row[0] != "save" or operation_row[1] != request_fingerprint:
                    raise TemplateWriteError(
                        "request_id_conflict",
                        "request_id was already used for a different template write",
                    )
                if operation_row[3] is not None:
                    operation_result = json.loads(operation_row[3])
                    affected_parents = operation_result.get("affected_parents", [])
                    try:
                        replayed_result = await self._template_write_result(
                            conn,
                            str(operation_row[2]),
                            replayed=True,
                            affected_parents=affected_parents,
                        )
                        replayed_result["current"] = True
                    except TemplateWriteError as exc:
                        if exc.code != "template_not_found":
                            raise
                        replayed_result = {
                            "name": str(operation_row[2]),
                            "body": body,
                            "canvas": canvas,
                            "created_at": operation_result["created_at"],
                            "updated_at": operation_result["updated_at"],
                            "affected_parents": affected_parents,
                            "replayed": True,
                            "current": False,
                            "warnings": [],
                        }
                    replayed_result["operation"] = "save"
                    replayed_result["committed"] = True
                    replayed_result["warnings"] = operation_result.get("warnings", [])
                    replayed_result["issues"] = operation_result.get("issues", [])
                    return replayed_result
                return await self._template_write_result(
                    conn, str(operation_row[2]), replayed=True, affected_parents=[]
                )

            async with conn.execute("SELECT name, body_json FROM templates") as cursor:
                template_rows = await cursor.fetchall()
            bodies: dict[str, dict[str, Any]] = {}
            for stored_name, raw_body in template_rows:
                try:
                    parsed = json.loads(raw_body)
                except (TypeError, ValueError):
                    continue
                if isinstance(parsed, dict):
                    bodies[str(stored_name)] = parsed

            if original_name is None:
                allowed_original_requirement_declarations = frozenset()
                if original is not None or expected_revision is not None or preserve_canvas:
                    raise TemplateWriteError(
                        "original_content_invalid",
                        "original content and revision must be absent when creating a template",
                    )
                canvas_to_write = canvas
            else:
                current_body = bodies.get(original_name)
                if current_body is None:
                    raise TemplateWriteError(
                        "template_not_found", f"template not found: {original_name}"
                    )
                async with conn.execute(
                    "SELECT canvas_json FROM template_canvas WHERE name = ?", (original_name,)
                ) as cursor:
                    canvas_row = await cursor.fetchone()
                current_canvas = json.loads(canvas_row[0]) if canvas_row is not None else None
                current = {"body": current_body, "canvas": current_canvas}
                if expected_revision is not None:
                    unchanged = (
                        original is None
                        and template_content_fingerprint(current) == expected_revision
                    )
                else:
                    unchanged = isinstance(original, dict) and _json_strict_equal(current, original)
                if not unchanged:
                    raise TemplateWriteError(
                        "template_changed",
                        "This template changed. Reload it before saving.",
                    )
                allowed_original_requirement_declarations = original_requirement_declarations(
                    current_body
                )
                canvas_to_write = current_canvas if preserve_canvas else canvas

            overlay = dict(bodies)
            if original_name is not None:
                overlay.pop(original_name, None)
            if isinstance(target_name, str):
                overlay[target_name] = body
            errors, warnings, issues = validate_template_issue_report(
                body,
                ref_loader=overlay.get,
                agent_ids_by_provider=agent_ids_by_provider,
                allowed_original_requirement_declarations=(
                    allowed_original_requirement_declarations
                ),
            )
            if errors:
                raise TemplateWriteError(
                    "template_invalid",
                    "; ".join(errors),
                    details={
                        "errors": errors,
                        "issues": [issue for issue in issues if issue["severity"] == "error"],
                    },
                )
            affected: dict[str, dict[str, Any]] = {}
            if original_name is not None and target_name != original_name:
                for parent_name, parent_body in list(overlay.items()):
                    if parent_name == target_name:
                        continue
                    rewritten = json.loads(json.dumps(parent_body, ensure_ascii=False))
                    changed = False
                    for step in (rewritten.get("steps") or {}).values():
                        if isinstance(step, dict) and step.get("template_ref") == original_name:
                            step["template_ref"] = target_name
                            changed = True
                    if changed:
                        overlay[parent_name] = rewritten
                        affected[parent_name] = rewritten

            def references(
                candidate: dict[str, Any], target: str, lookup: dict[str, dict[str, Any]]
            ) -> bool:
                pending = [candidate]
                seen: set[str] = set()
                while pending:
                    current = pending.pop()
                    for step in (current.get("steps") or {}).values():
                        if not isinstance(step, dict):
                            continue
                        ref = step.get("template_ref")
                        if not isinstance(ref, str) or not ref or ref in seen:
                            continue
                        if ref == target:
                            return True
                        seen.add(ref)
                        child = lookup.get(ref)
                        if isinstance(child, dict):
                            pending.append(child)
                return False

            if target_name in bodies and target_name != original_name:
                raise TemplateWriteError(
                    "template_exists", f"template already exists: {target_name}"
                )
            parent_names = set(affected)
            if original_name is not None:
                parent_names.update(
                    parent_name
                    for parent_name, parent_body in bodies.items()
                    if parent_name != original_name
                    and references(parent_body, original_name, bodies)
                )
            for parent_name in sorted(parent_names):
                parent_body = overlay[parent_name]
                parent_errors, _, parent_issues = validate_template_issue_report(
                    parent_body,
                    ref_loader=overlay.get,
                    allowed_original_requirement_declarations=(
                        original_requirement_declarations(bodies[parent_name])
                    ),
                )
                previous_errors, _, _ = validate_template_issue_report(
                    bodies.get(parent_name, parent_body),
                    ref_loader=bodies.get,
                    allowed_original_requirement_declarations=(
                        original_requirement_declarations(bodies[parent_name])
                    ),
                )
                new_errors = [error for error in parent_errors if error not in set(previous_errors)]
                if new_errors:
                    errors = [f"template {parent_name}: {error}" for error in new_errors]
                    parent_error_set = set(new_errors)
                    new_issues = [
                        {
                            **issue,
                            "message": f"template {parent_name}: {issue['message']}",
                            "reference_path": [str(target_name), parent_name],
                        }
                        for issue in parent_issues
                        if issue["severity"] == "error" and issue["message"] in parent_error_set
                    ]
                    raise TemplateWriteError(
                        "template_invalid",
                        "; ".join(errors),
                        details={"errors": errors, "issues": new_issues},
                    )

            encoded_body = json.dumps(body, ensure_ascii=False)
            if original_name is None:
                await conn.execute(
                    "INSERT INTO templates(name, body_json, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?)",
                    (target_name, encoded_body, updated_at, updated_at),
                )
            elif target_name == original_name:
                await conn.execute(
                    "UPDATE templates SET body_json = ?, updated_at = ? WHERE name = ?",
                    (encoded_body, updated_at, original_name),
                )
            else:
                await conn.execute(
                    "UPDATE templates SET name = ?, body_json = ?, updated_at = ? WHERE name = ?",
                    (target_name, encoded_body, updated_at, original_name),
                )
                await conn.execute(
                    "UPDATE template_canvas SET name = ?, updated_at = ? WHERE name = ?",
                    (target_name, updated_at, original_name),
                )
            for parent_name, parent_body in affected.items():
                await conn.execute(
                    "UPDATE templates SET body_json = ?, updated_at = ? WHERE name = ?",
                    (json.dumps(parent_body, ensure_ascii=False), updated_at, parent_name),
                )
            if canvas_to_write is None:
                await conn.execute("DELETE FROM template_canvas WHERE name = ?", (target_name,))
            else:
                await conn.execute(
                    "INSERT INTO template_canvas(name, canvas_json, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?) ON CONFLICT(name) DO UPDATE SET"
                    " canvas_json = excluded.canvas_json, updated_at = excluded.updated_at",
                    (
                        target_name,
                        json.dumps(canvas_to_write, ensure_ascii=False),
                        updated_at,
                        updated_at,
                    ),
                )
            result = await self._template_write_result(
                conn,
                target_name,
                replayed=False,
                affected_parents=sorted(affected),
            )
            result["warnings"] = warnings
            result["issues"] = [issue for issue in issues if issue["severity"] == "warning"]
            result["operation"] = "save"
            result["committed"] = True
            result["current"] = True
            operation_result = {
                "affected_parents": result["affected_parents"],
                "warnings": result["warnings"],
                "issues": result["issues"],
                "created_at": result["created_at"],
                "updated_at": result["updated_at"],
            }
            await conn.execute(
                "INSERT INTO template_write_operations"
                " (request_id, operation, request_fingerprint, result_name, result_json, created_at)"
                " VALUES (?, 'save', ?, ?, ?, ?)",
                (
                    request_id,
                    request_fingerprint,
                    target_name,
                    json.dumps(operation_result, ensure_ascii=False),
                    updated_at,
                ),
            )
            return result

    async def delete_template_atomic(
        self,
        *,
        name: str,
        original: dict[str, Any] | None,
        request_id: str,
        request_fingerprint: str,
        updated_at: str,
        expected_revision: str | None = None,
    ) -> dict[str, Any]:
        """Delete an unchanged, unreferenced template in one transaction.

        The caller supplies either the complete ``original`` content or an
        ``expected_revision`` computed from that content.
        """
        async with self._atomic_write() as conn:
            async with conn.execute(
                "SELECT operation, request_fingerprint, result_name, result_json"
                " FROM template_write_operations WHERE request_id = ?",
                (request_id,),
            ) as cursor:
                operation_row = await cursor.fetchone()
            if operation_row is not None:
                if operation_row[0] != "delete" or operation_row[1] != request_fingerprint:
                    raise TemplateWriteError(
                        "request_id_conflict",
                        "request_id was already used for a different template write",
                    )
                if operation_row[3] is not None:
                    replayed_result = json.loads(operation_row[3])
                    replayed_result["replayed"] = True
                    replayed_result["operation"] = "delete"
                    replayed_result["committed"] = True
                    return replayed_result
                return {
                    "deleted": operation_row[2],
                    "replayed": True,
                    "operation": "delete",
                    "committed": True,
                }
            async with conn.execute(
                "SELECT body_json, created_at, updated_at FROM templates WHERE name = ?", (name,)
            ) as cursor:
                row = await cursor.fetchone()
            if row is None:
                raise TemplateWriteError("template_not_found", f"template not found: {name}")
            async with conn.execute(
                "SELECT canvas_json FROM template_canvas WHERE name = ?", (name,)
            ) as cursor:
                canvas_row = await cursor.fetchone()
            current = {
                "body": json.loads(row[0]),
                "canvas": json.loads(canvas_row[0]) if canvas_row is not None else None,
            }
            if expected_revision is not None:
                unchanged = (
                    original is None and template_content_fingerprint(current) == expected_revision
                )
            else:
                unchanged = isinstance(original, dict) and _json_strict_equal(current, original)
            if not unchanged:
                raise TemplateWriteError(
                    "template_changed", "This template changed. Reload it before deleting."
                )
            references: list[dict[str, str]] = []
            async with conn.execute(
                "SELECT name, body_json FROM templates WHERE name != ?", (name,)
            ) as cursor:
                rows = await cursor.fetchall()
            for parent_name, raw_body in rows:
                try:
                    parent_body = json.loads(raw_body)
                except (TypeError, ValueError):
                    continue
                for step_id, step in (parent_body.get("steps") or {}).items():
                    if isinstance(step, dict) and step.get("template_ref") == name:
                        references.append(
                            {
                                "template": str(parent_name),
                                "step_id": str(step_id),
                                "path": f"steps.{step_id}.template_ref",
                            }
                        )
            if references:
                raise TemplateWriteError(
                    "template_in_use",
                    f"template is referenced and cannot be deleted: {name}",
                    details={"references": references},
                )
            await conn.execute("DELETE FROM template_canvas WHERE name = ?", (name,))
            await conn.execute("DELETE FROM templates WHERE name = ?", (name,))
            result = {
                "deleted": name,
                "replayed": False,
                "operation": "delete",
                "committed": True,
            }
            await conn.execute(
                "INSERT INTO template_write_operations"
                " (request_id, operation, request_fingerprint, result_name, result_json, created_at)"
                " VALUES (?, 'delete', ?, ?, ?, ?)",
                (
                    request_id,
                    request_fingerprint,
                    name,
                    json.dumps(result, ensure_ascii=False),
                    updated_at,
                ),
            )
            return result

    @staticmethod
    async def _template_write_result(
        conn: aiosqlite.Connection,
        name: str,
        *,
        replayed: bool,
        affected_parents: list[str],
    ) -> dict[str, Any]:
        """Read a save response from inside the active template transaction."""
        async with conn.execute("SELECT * FROM templates WHERE name = ?", (name,)) as cursor:
            row = await cursor.fetchone()
            columns = [description[0] for description in cursor.description or []]
        if row is None:
            raise TemplateWriteError(
                "template_not_found", f"saved template no longer exists: {name}"
            )
        template = dict(zip(columns, row, strict=True))
        async with conn.execute(
            "SELECT canvas_json FROM template_canvas WHERE name = ?", (name,)
        ) as cursor:
            canvas_row = await cursor.fetchone()
        return {
            "name": name,
            "body": json.loads(template["body_json"]),
            "canvas": json.loads(canvas_row[0]) if canvas_row is not None else None,
            "created_at": template["created_at"],
            "updated_at": template["updated_at"],
            "affected_parents": affected_parents,
            "replayed": replayed,
            "warnings": [],
        }

    async def expand_template_snapshot(self, body_json: str) -> str:
        """Resolve sub-template name references into embedded template objects.

        Every referenced row is read inside one read transaction, so the copy
        cannot observe a referenced template being edited or deleted half-way
        through. Returns the expanded body as JSON text; raises
        TemplateRefMissing when a referenced template does not exist (the
        caller rejects accepting the task). A body whose sub-template steps
        already carry embedded copies (a frozen snapshot being re-published)
        passes through unchanged.
        """
        # Function-level import: the conductor package owns the expansion logic
        from podium.conductor.subtemplate import expand_template_refs, sub_template_steps

        body = loads_deep(body_json)
        if not isinstance(body, dict):
            return body_json
        bodies: dict[str, dict[str, Any] | None] = {}

        async def collect(root: dict[str, Any]) -> None:
            """Load referenced bodies with an explicit work list inside the transaction."""
            pending = [root]
            while pending:
                current = pending.pop()
                for _, step in sub_template_steps(current):
                    if isinstance(step.get("template"), dict):
                        continue
                    ref = step.get("template_ref")
                    if not isinstance(ref, str) or not ref or ref in bodies:
                        continue
                    raw = await self._load_template_body_json_locked(ref)
                    try:
                        loaded = json.loads(raw) if raw is not None else None
                    except (TypeError, ValueError):
                        loaded = None
                    parsed = loaded if isinstance(loaded, dict) else None
                    bodies[ref] = parsed
                    if parsed is not None:
                        pending.append(parsed)

        conn = self._conn
        async with self._txn_lock:
            self._in_explicit_txn = True
            try:
                await conn.execute("BEGIN")
            except BaseException:
                self._in_explicit_txn = False
                raise
            try:
                await collect(body)
                expanded = expand_template_refs(body, bodies.get)
                result = dumps_deep(expanded)
            except BaseException:
                self._in_explicit_txn = False
                with contextlib.suppress(Exception):
                    await conn.execute("ROLLBACK")
                raise
            self._in_explicit_txn = False
            await conn.execute("COMMIT")
            return result

    async def _load_template_body_json_locked(self, name: str) -> str | None:
        """One template body read inside the open expansion transaction (same connection, no extra commit)."""
        row = await self._fetch_one("SELECT body_json FROM templates WHERE name = ?", (name,))
        return str(row[0]) if row is not None else None

    async def get_template_canvas(self, name: str) -> dict[str, Any] | None:
        """Take the canvas row of a template (None when the template has never saved a canvas)."""
        row = await self._fetch_one("SELECT * FROM template_canvas WHERE name = ?", (name,))
        return _row_to_dict(row) if row is not None else None

    async def upsert_template_canvas(self, *, name: str, canvas_json: str, updated_at: str) -> bool:
        """Write a canvas without letting version 2 replace version 3; return whether it was saved."""
        cursor = await self._conn.execute(
            "INSERT INTO template_canvas(name, canvas_json, created_at, updated_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(name) DO UPDATE SET canvas_json = excluded.canvas_json, updated_at = excluded.updated_at"
            " WHERE json_extract(template_canvas.canvas_json, '$.version') != 3"
            " OR json_extract(excluded.canvas_json, '$.version') = 3",
            (name, canvas_json, updated_at, updated_at),
        )
        await self._commit()
        return bool(cursor.rowcount)

    # ---- binding ----

    async def get_binding(
        self, session_id: str, provider: str, conversation: str = "main"
    ) -> str | None:
        """Query the binding: returns agent_session_id on a hit; None when not found.

        conversation is the conversation slot (schema v2); omitting it means the
        main slot main, behavior identical to v1.
        """
        row = await self._fetch_one(
            "SELECT agent_session_id FROM bindings"
            " WHERE session_id = ? AND provider = ? AND conversation = ?",
            (session_id, provider, conversation),
        )
        return str(row[0]) if row is not None else None

    async def put_binding(
        self,
        session_id: str,
        provider: str,
        agent_session_id: str,
        updated_at: str,
        conversation: str = "main",
    ) -> None:
        """Write back the binding (key = (session_id, provider, conversation), overwrite)."""
        await self._conn.execute(
            "INSERT INTO bindings(session_id, provider, agent_session_id, updated_at,"
            " conversation) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(session_id, provider, conversation) DO UPDATE SET"
            " agent_session_id = excluded.agent_session_id, updated_at = excluded.updated_at",
            (session_id, provider, agent_session_id, updated_at, conversation),
        )
        await self._commit()

    async def list_bindings(self, session_id: str) -> list[dict[str, str]]:
        """Return every native provider binding for one session in stable order."""

        rows = await self._fetch_all(
            "SELECT provider, conversation, agent_session_id FROM bindings"
            " WHERE session_id = ? ORDER BY provider, conversation",
            (session_id,),
        )
        return [
            {
                "provider": str(row[0]),
                "conversation": str(row[1]),
                "agent_session_id": str(row[2]),
            }
            for row in rows
        ]

    async def insert_mcp_server(
        self,
        *,
        server_id: str,
        name: str,
        base_json: str | None,
        overrides_json: str,
        enabled: bool,
        ts: str,
    ) -> None:
        """Insert one MCP server row (UNIQUE conflict is handled by the API layer as 409 mcp_name_taken)."""
        await self._conn.execute(
            "INSERT INTO mcp_servers(id, name, base_json, overrides_json, enabled,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (server_id, name, base_json, overrides_json, int(enabled), ts, ts),
        )
        await self._commit()

    async def get_mcp_server(self, server_id: str) -> dict[str, Any] | None:
        """Get one MCP server by id (None = does not exist)."""
        row = await self._fetch_one(
            "SELECT id, name, base_json, overrides_json, enabled, created_at, updated_at"
            " FROM mcp_servers WHERE id = ?",
            (server_id,),
        )
        if row is None:
            return None
        return {
            "id": row[0],
            "name": row[1],
            "base_json": row[2],
            "overrides_json": row[3],
            "enabled": bool(row[4]),
            "created_at": row[5],
            "updated_at": row[6],
        }

    async def get_mcp_server_by_name(self, name: str) -> dict[str, Any] | None:
        """Get one MCP server by name (used by the API layer to check name conflicts)."""
        row = await self._fetch_one(
            "SELECT id, name, base_json, overrides_json, enabled, created_at, updated_at"
            " FROM mcp_servers WHERE name = ?",
            (name,),
        )
        if row is None:
            return None
        return {
            "id": row[0],
            "name": row[1],
            "base_json": row[2],
            "overrides_json": row[3],
            "enabled": bool(row[4]),
            "created_at": row[5],
            "updated_at": row[6],
        }

    async def list_mcp_servers(self) -> list[dict[str, Any]]:
        """The full MCP server list (sorted by name; the volume is small so no pagination)."""
        rows = await self._fetch_all(
            "SELECT id, name, base_json, overrides_json, enabled, created_at, updated_at"
            " FROM mcp_servers ORDER BY name"
        )
        return [
            {
                "id": row[0],
                "name": row[1],
                "base_json": row[2],
                "overrides_json": row[3],
                "enabled": bool(row[4]),
                "created_at": row[5],
                "updated_at": row[6],
            }
            for row in rows
        ]

    async def update_mcp_server(
        self,
        server_id: str,
        *,
        name: str | None = None,
        base_json: str | None = ...,
        overrides_json: str | None = None,
        enabled: bool | None = None,
        ts: str = "",
    ) -> bool:
        """Partial update (PATCH semantics; only the passed fields are updated).

        base_json defaults to ... (missing): "explicitly set to null" and "not
        updating" are distinguished — the former changes the shared value to
        absent (the overrides must be non-empty), the latter keeps it as is.
        Returns whether the row exists.
        """
        existing = await self.get_mcp_server(server_id)
        if existing is None:
            return False
        updates: list[tuple[str, Any]] = []
        if name is not None:
            updates.append(("name", name))
        if base_json is not ...:
            updates.append(("base_json", base_json))
        if overrides_json is not None:
            updates.append(("overrides_json", overrides_json))
        if enabled is not None:
            updates.append(("enabled", int(enabled)))
        updates.append(("updated_at", ts or now_ts()))
        assignments = ", ".join(f"{column} = ?" for column, _ in updates)
        await self._conn.execute(
            f"UPDATE mcp_servers SET {assignments} WHERE id = ?",
            (*[value for _, value in updates], server_id),
        )
        await self._commit()
        return True

    async def delete_mcp_server(self, server_id: str) -> bool:
        """Delete mcp server."""
        cursor = await self._conn.execute("DELETE FROM mcp_servers WHERE id = ?", (server_id,))
        await self._commit()
        return cursor.rowcount > 0

    async def get_agents_md_section(self, provider: str) -> dict[str, Any] | None:
        """Get one AGENTS.md section (provider='global' is the shared section; None = not configured)."""
        row = await self._fetch_one(
            "SELECT content, updated_at FROM agents_md_sections WHERE provider = ?",
            (provider,),
        )
        if row is None:
            return None
        return {"provider": provider, "content": row[0], "updated_at": row[1]}

    async def list_agents_md_sections(self) -> list[dict[str, Any]]:
        """The full section list (only configured ones; the diff sections are not fabricated)."""
        rows = await self._fetch_all(
            "SELECT provider, content, updated_at FROM agents_md_sections ORDER BY provider"
        )
        return [{"provider": row[0], "content": row[1], "updated_at": row[2]} for row in rows]

    async def upsert_agents_md_section(self, provider: str, content: str, ts: str) -> None:
        """Write one section (the shared section and diff sections share the same table, keyed by provider)."""
        await self._conn.execute(
            "INSERT INTO agents_md_sections(provider, content, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT(provider) DO UPDATE SET content = excluded.content,"
            " updated_at = excluded.updated_at",
            (provider, content, ts),
        )
        await self._commit()

    async def delete_agents_md_section(self, provider: str) -> bool:
        """Delete one diff section (returns whether the row existed)."""
        cursor = await self._conn.execute(
            "DELETE FROM agents_md_sections WHERE provider = ?", (provider,)
        )
        await self._commit()
        return cursor.rowcount > 0

    async def insert_skill(self, *, skill_id: str, name: str, description: str, ts: str) -> None:
        """Insert one skill metadata row (the file package is in the extensions directory; UNIQUE conflicts surface as errors)."""
        await self._conn.execute(
            "INSERT INTO skills(id, name, description, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (skill_id, name, description, ts, ts),
        )
        await self._commit()

    async def get_skill(self, skill_id: str) -> dict[str, Any] | None:
        """Get one skill by id (None = does not exist)."""
        row = await self._fetch_one(
            "SELECT id, name, description, created_at, updated_at FROM skills WHERE id = ?",
            (skill_id,),
        )
        if row is None:
            return None
        return {
            "id": row[0],
            "name": row[1],
            "description": row[2],
            "created_at": row[3],
            "updated_at": row[4],
        }

    async def list_skills(self) -> list[dict[str, Any]]:
        """The full skill list (sorted by name)."""
        rows = await self._fetch_all(
            "SELECT id, name, description, created_at, updated_at FROM skills ORDER BY name"
        )
        return [
            {
                "id": row[0],
                "name": row[1],
                "description": row[2],
                "created_at": row[3],
                "updated_at": row[4],
            }
            for row in rows
        ]

    async def get_skill_by_name(self, name: str) -> dict[str, Any] | None:
        """Get one skill by name (used by the API layer to check name conflicts)."""
        row = await self._fetch_one(
            "SELECT id, name, description, created_at, updated_at FROM skills WHERE name = ?",
            (name,),
        )
        if row is None:
            return None
        return {
            "id": row[0],
            "name": row[1],
            "description": row[2],
            "created_at": row[3],
            "updated_at": row[4],
        }

    async def update_skill_description(self, skill_id: str, description: str, ts: str) -> bool:
        """Update a skill's description (extracted from the SKILL.md frontmatter; manual editing is not allowed)."""
        cursor = await self._conn.execute(
            "UPDATE skills SET description = ?, updated_at = ? WHERE id = ?",
            (description, ts, skill_id),
        )
        await self._commit()
        return cursor.rowcount > 0

    async def delete_skill(self, skill_id: str) -> bool:
        """Delete one skill metadata row (the directory is removed by the caller)."""
        cursor = await self._conn.execute("DELETE FROM skills WHERE id = ?", (skill_id,))
        await self._commit()
        return cursor.rowcount > 0

    async def list_provision_ledger(self) -> list[dict[str, Any]]:
        """List provision ledger."""
        rows = await self._fetch_all(
            "SELECT provider, kind, name, last_synced_at FROM provision_ledger"
            " ORDER BY provider, kind, name"
        )
        return [
            {"provider": row[0], "kind": row[1], "name": row[2], "last_synced_at": row[3]}
            for row in rows
        ]

    async def ledger_has_row(self, provider: str, kind: str, name: str) -> bool:
        """Whether a ledger row exists (the AGENTS.md residual-cleanup check uses it)."""
        return (
            await self._fetch_one(
                "SELECT 1 FROM provision_ledger WHERE provider = ? AND kind = ? AND name = ?",
                (provider, kind, name),
            )
            is not None
        )

    async def ledger_align(self, provider: str, kind: str, names: list[str], ts: str) -> None:
        """Align the (provider, kind) ledger to this round's applied list.

        Called only when "this round's manifest has a target for that (provider, kind)
        and the target succeeded": rows outside the list are deleted, rows inside
        the list are written (overwriting last_synced_at). A kind absent from the
        manifest does not call this (keeping the original rows — the switch-off
        exemption semantics depend on this, design D12).
        """
        await self._conn.execute(
            "DELETE FROM provision_ledger WHERE provider = ? AND kind = ?",
            (provider, kind),
        )
        for name in names:
            await self._conn.execute(
                "INSERT OR REPLACE INTO provision_ledger(provider, kind, name, last_synced_at)"
                " VALUES (?, ?, ?, ?)",
                (provider, kind, name, ts),
            )
        await self._commit()

    async def insert_sync_run(self, *, run_id: str, trigger: str, started_at: str) -> None:
        """Write one sync run row (initial status = running)."""
        await self._conn.execute(
            "INSERT INTO sync_runs(id, trigger, status, started_at) VALUES (?, ?, 'running', ?)",
            (run_id, trigger, started_at),
        )
        await self._commit()

    async def finish_sync_run(
        self, run_id: str, *, status: str, finished_at: str, result_json: str | None
    ) -> None:
        """Conclude one sync run (write the status and the baton sync result)."""
        await self._conn.execute(
            "UPDATE sync_runs SET status = ?, finished_at = ?, result_json = ? WHERE id = ?",
            (status, finished_at, result_json, run_id),
        )
        await self._commit()

    async def get_sync_run(self, run_id: str) -> dict[str, Any] | None:
        """Get one sync run by id (result_json is already parsed into result)."""
        row = await self._fetch_one(
            "SELECT id, trigger, status, started_at, finished_at, result_json"
            " FROM sync_runs WHERE id = ?",
            (run_id,),
        )
        if row is None:
            return None
        return {
            "id": row[0],
            "trigger": row[1],
            "status": row[2],
            "started_at": row[3],
            "finished_at": row[4],
            "result": json.loads(row[5]) if row[5] else None,
        }

    async def list_sync_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        """The recent sync run list (started_at descending; limit caps at 100)."""
        limit = max(0, min(limit, 100))
        rows = await self._fetch_all(
            "SELECT id, trigger, status, started_at, finished_at, result_json"
            " FROM sync_runs ORDER BY started_at DESC, id DESC LIMIT ?",
            (limit,),
        )
        return [
            {
                "id": row[0],
                "trigger": row[1],
                "status": row[2],
                "started_at": row[3],
                "finished_at": row[4],
                "result": json.loads(row[5]) if row[5] else None,
            }
            for row in rows
        ]
