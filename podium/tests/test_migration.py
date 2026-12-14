"""Schema migration tests (design doc §4.5 / §7 / §10 C0 + C4 schema v3 + P1.5 schema v4).

Coverage: a v1 database upgrades to v2, then evolves to v3 (the messages
dedup unique index takes job_id in), then to v4 (three nullable columns added:
jobs.wait_kind / jobs.waiting_request_json / turns.resumed_from), then to v5
(the job_activations table added); turns / bindings are rebuilt with data
intact (row counts and content match, new columns take defaults), provider
loses its NOT NULL constraint, the bindings primary key includes conversation
(legacy rows get 'main'), the new tables exist, messages / events have a
job_id column, migrations are idempotent (a second startup changes nothing),
and a fresh database is created directly at the latest schema.
"""

from __future__ import annotations

import json
from pathlib import Path

import aiosqlite
import pytest

from podium.db import _SCHEMA_SQL, SCHEMA_VERSION, Database, read_schema_version
from podium.store import Store

# v1 DDL (identical to the finalized schema v1; used to build a v1 database first)
_V1_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE sessions (
    session_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '',
    default_provider TEXT, default_workdir TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE bindings (
    session_id TEXT NOT NULL, provider TEXT NOT NULL,
    agent_session_id TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (session_id, provider));
CREATE TABLE turns (
    turn_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, provider TEXT NOT NULL,
    agent TEXT, workdir TEXT NOT NULL, prompt_json TEXT NOT NULL,
    status TEXT NOT NULL, stop_reason TEXT, exit_code INTEGER,
    baton_instance TEXT, baton_version TEXT, agent_session_id TEXT,
    error_code TEXT, error_message TEXT, created_at TEXT NOT NULL,
    started_at TEXT, finished_at TEXT, duration_ms INTEGER,
    usage_json TEXT, prompt_summary TEXT, open_tool_calls_json TEXT);
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, turn_id TEXT NOT NULL,
    session_id TEXT NOT NULL, message_id TEXT NOT NULL, role TEXT NOT NULL,
    subagent TEXT, origin TEXT NOT NULL, content_json TEXT NOT NULL,
    content_text TEXT NOT NULL, synthetic_message_id INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL, ended_at TEXT);
CREATE TABLE tool_calls (
    turn_id TEXT NOT NULL, tool_call_id TEXT NOT NULL, session_id TEXT NOT NULL,
    title TEXT, name TEXT, kind TEXT, action TEXT, targets_json TEXT,
    status TEXT, background INTEGER NOT NULL DEFAULT 0, content_json TEXT,
    locations_json TEXT, raw_json TEXT, started_at TEXT, ended_at TEXT,
    PRIMARY KEY (turn_id, tool_call_id));
CREATE TABLE events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL UNIQUE,
    turn_id TEXT NOT NULL, session_id TEXT NOT NULL, event TEXT NOT NULL,
    ts TEXT NOT NULL, payload_json TEXT NOT NULL);
CREATE TABLE metadata_snapshots (
    cache_key TEXT PRIMARY KEY, provider TEXT NOT NULL, workdir TEXT,
    payload_json TEXT NOT NULL, collected_at TEXT NOT NULL);
"""

NEW_TABLES = (
    "templates",
    "jobs",
    "artifacts",
    "job_transitions",
    "job_activations",
    "queued_tasks",
)
OLD_TABLES = (
    "meta",
    "sessions",
    "bindings",
    "turns",
    "messages",
    "tool_calls",
    "events",
    "metadata_snapshots",
)

# v3 DDL (only the turns / jobs tables are listed — schema v4 only adds columns
# to these two tables; the remaining tables are created by init_schema's full
# schema with IF NOT EXISTS and do not affect the migration path under test)
_V3_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE turns (
    turn_id           TEXT PRIMARY KEY,
    session_id        TEXT NOT NULL,
    provider          TEXT,
    agent             TEXT,
    thought_level     TEXT,
    workdir           TEXT NOT NULL,
    prompt_json       TEXT NOT NULL,
    status            TEXT NOT NULL,
    stop_reason       TEXT,
    exit_code         INTEGER,
    baton_instance    TEXT,
    baton_version     TEXT,
    agent_session_id  TEXT,
    error_code        TEXT,
    error_message     TEXT,
    created_at        TEXT NOT NULL,
    started_at        TEXT,
    finished_at       TEXT,
    duration_ms       INTEGER,
    usage_json        TEXT,
    prompt_summary    TEXT,
    open_tool_calls_json TEXT,
    mode              TEXT NOT NULL DEFAULT 'single',
    template_name     TEXT,
    template_version  INTEGER,
    template_json     TEXT,
    response_text     TEXT
);
CREATE TABLE jobs (
    job_id              TEXT PRIMARY KEY,
    turn_id             TEXT NOT NULL,
    session_id          TEXT NOT NULL,
    kind                TEXT NOT NULL DEFAULT 'step',
    step_id             TEXT NOT NULL,
    iteration           INTEGER NOT NULL DEFAULT 1,
    seq                 INTEGER NOT NULL,
    provider            TEXT NOT NULL,
    agent               TEXT,
    workdir             TEXT NOT NULL,
    conversation        TEXT,
    thought_level       TEXT,
    prompt_json         TEXT NOT NULL,
    prompt_history_json TEXT,
    format_retry_count  INTEGER NOT NULL DEFAULT 0,
    status              TEXT NOT NULL,
    stop_reason         TEXT,
    exit_code           INTEGER,
    output_json         TEXT,
    error_code          TEXT,
    error_message       TEXT,
    baton_instance      TEXT,
    baton_version       TEXT,
    agent_session_id    TEXT,
    usage_json          TEXT,
    duration_ms         INTEGER,
    created_at          TEXT NOT NULL,
    started_at          TEXT,
    finished_at         TEXT
);
"""


async def _table_names(conn: aiosqlite.Connection) -> set[str]:
    async with conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ) as cursor:
        return {row[0] for row in await cursor.fetchall()}


async def _columns(conn: aiosqlite.Connection, table: str) -> list[str]:
    async with conn.execute(f"PRAGMA table_info({table})") as cursor:
        return [row[1] for row in await cursor.fetchall()]


async def _make_v1_db(path: Path) -> dict[str, list[tuple]]:
    """Build a v1 database with existing data; returns the original rows used for comparison before the copy."""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(_V1_SCHEMA)
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '1')")
        await conn.execute(
            "INSERT INTO sessions VALUES ('cs_a', 'sessionA', 'fake', '/w', 't1', 't1')"
        )
        await conn.executemany(
            "INSERT INTO bindings VALUES (?, ?, ?, ?)",
            [("cs_a", "fake", "ag_1", "t1"), ("cs_a", "other", "ag_2", "t2")],
        )
        turn_rows = [
            (
                "tn_1",
                "cs_a",
                "fake",
                None,
                "/w",
                "[]",
                "completed",
                None,
                0,
                None,
                None,
                None,
                None,
                None,
                "t1",
                None,
                "t2",
                5,
                None,
                None,
                None,
            ),
            (
                "tn_2",
                "cs_a",
                "fake",
                "reviewer",
                "/w",
                "[]",
                "failed",
                "exit",
                2,
                None,
                None,
                None,
                "run_failed",
                "boom",
                "t3",
                None,
                "t4",
                9,
                None,
                None,
                None,
            ),
        ]
        await conn.executemany("INSERT INTO turns VALUES (" + ",".join(["?"] * 21) + ")", turn_rows)
        await conn.execute(
            "INSERT INTO messages(turn_id, session_id, message_id, role, origin,"
            " content_json, content_text, started_at)"
            " VALUES ('tn_1', 'cs_a', 'm1', 'user', 'podium', '[]', 'hello', 't1')"
        )
        await conn.execute(
            "INSERT INTO events(event_id, turn_id, session_id, event, ts, payload_json)"
            " VALUES ('e1', 'tn_1', 'cs_a', 'turn.started', 't1', '{}')"
        )
        await conn.commit()
    return {"turns": turn_rows}


async def _make_v3_db(path: Path) -> None:
    """Build a v3-shaped database (turns / jobs missing the three schema v4 columns) with existing data."""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(_V3_SCHEMA)
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '3')")
        await conn.execute(
            "INSERT INTO turns(turn_id, session_id, provider, workdir, prompt_json,"
            " status, created_at) VALUES ('tn_v3', 'cs_v3', 'fake', '/w', '[]',"
            " 'completed', 't1')"
        )
        await conn.execute(
            "INSERT INTO jobs(job_id, turn_id, session_id, step_id, seq, provider,"
            " workdir, prompt_json, status, created_at)"
            " VALUES ('jb_v3', 'tn_v3', 'cs_v3', 's1', 1, 'fake', '/w', '[]',"
            " 'completed', 't1')"
        )
        await conn.commit()


async def _make_v4_db(path: Path) -> None:
    """Build a v4-shaped database: create the full current schema, then drop the
    job_activations table (and its index) that only exists in v5, write the
    version back to 4, and insert one existing turn row."""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(_SCHEMA_SQL)
        await conn.execute("DROP TABLE IF EXISTS job_activations")
        await conn.execute("DROP INDEX IF EXISTS idx_job_activations_turn")
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '4')")
        await conn.execute(
            "INSERT INTO turns(turn_id, session_id, provider, workdir, prompt_json,"
            " status, created_at) VALUES ('tn_v4', 'cs_v4', 'fake', '/w', '[]',"
            " 'completed', 't1')"
        )
        await conn.commit()


async def _make_v5_db(path: Path) -> None:
    """Build a v5-shaped database: create the full current schema, then drop the
    queued_tasks table (and its index) that only exists in v6, write the
    version back to 5, and insert one existing turn row."""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(_SCHEMA_SQL)
        await conn.execute("DROP TABLE IF EXISTS queued_tasks")
        await conn.execute("DROP INDEX IF EXISTS idx_queued_tasks_session")
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '5')")
        await conn.execute(
            "INSERT INTO turns(turn_id, session_id, provider, workdir, prompt_json,"
            " status, created_at) VALUES ('tn_v5', 'cs_v5', 'fake', '/w', '[]',"
            " 'completed', 't1')"
        )
        await conn.commit()


# v6 DDL of the four affected tables (without the model columns — schema v7 adds them;
# the remaining tables are created by init_schema's full schema with IF NOT EXISTS)
_V6_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE sessions (
    session_id       TEXT PRIMARY KEY,
    title            TEXT NOT NULL DEFAULT '',
    default_provider TEXT,
    default_workdir  TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE TABLE turns (
    turn_id           TEXT PRIMARY KEY,
    session_id        TEXT NOT NULL,
    provider          TEXT,
    agent             TEXT,
    thought_level     TEXT,
    workdir           TEXT NOT NULL,
    prompt_json       TEXT NOT NULL,
    status            TEXT NOT NULL,
    mode              TEXT NOT NULL DEFAULT 'single',
    created_at        TEXT NOT NULL
);
CREATE TABLE jobs (
    job_id              TEXT PRIMARY KEY,
    turn_id             TEXT NOT NULL,
    session_id          TEXT NOT NULL,
    step_id             TEXT NOT NULL,
    seq                 INTEGER NOT NULL,
    provider            TEXT NOT NULL,
    workdir             TEXT NOT NULL,
    conversation        TEXT,
    thought_level       TEXT,
    prompt_json         TEXT NOT NULL,
    status              TEXT NOT NULL,
    created_at          TEXT NOT NULL
);
CREATE TABLE queued_tasks (
    queue_id        TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    provider        TEXT,
    agent           TEXT,
    thought_level   TEXT,
    workdir         TEXT NOT NULL,
    prompt_json     TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
"""


async def _make_v6_db(path: Path) -> None:
    """Build a v6-shaped database (the four tables without the model columns) with existing data."""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(_V6_SCHEMA)
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '6')")
        await conn.execute(
            "INSERT INTO sessions(session_id, title, default_provider, default_workdir,"
            " created_at, updated_at) VALUES ('cs_v6', 'session', 'fake', '/w', 't1', 't1')"
        )
        await conn.execute(
            "INSERT INTO turns(turn_id, session_id, provider, workdir, prompt_json,"
            " status, created_at) VALUES ('tn_v6', 'cs_v6', 'fake', '/w', '[]',"
            " 'completed', 't1')"
        )
        await conn.commit()


@pytest.mark.asyncio
async def test_v5_migration_adds_job_activations(tmp_path: Path) -> None:
    """v4 -> v5: the job_activations table (activation registry) is added, existing data is
    preserved as-is, and a second startup is idempotent."""
    path = tmp_path / "v4.db"
    await _make_v4_db(path)
    db = Database(path)
    await db.connect()
    await db.init_schema()
    conn = db.connection
    assert await read_schema_version(path) == SCHEMA_VERSION
    assert "job_activations" in await _table_names(conn)
    # Table shape: the state enum carrier column and the registry fields are all present
    columns = await _columns(conn, "job_activations")
    for name in (
        "seq",
        "wave_seq",
        "source_job_id",
        "target_step_id",
        "state",
        "created_at",
    ):
        assert name in columns
    # Existing data untouched (the v4 turn row is still there as-is)
    async with conn.execute("SELECT turn_id, status FROM turns") as cursor:
        assert [tuple(row) for row in await cursor.fetchall()] == [("tn_v4", "completed")]
    # Idempotent: a second init_schema changes nothing
    await db.init_schema()
    assert await read_schema_version(path) == SCHEMA_VERSION
    await db.close()


@pytest.mark.asyncio
async def test_v6_migration_adds_queued_tasks(tmp_path: Path) -> None:
    """v5 -> v6: the queued_tasks table (the per-session task queue) is added, existing data is
    preserved as-is, and a second startup is idempotent."""
    path = tmp_path / "v5.db"
    await _make_v5_db(path)
    db = Database(path)
    await db.connect()
    await db.init_schema()
    conn = db.connection
    assert await read_schema_version(path) == SCHEMA_VERSION
    assert "queued_tasks" in await _table_names(conn)
    # Table shape: publish parameters, original prompt blocks, template snapshot and sort key all present
    columns = await _columns(conn, "queued_tasks")
    for name in (
        "queue_id",
        "session_id",
        "provider",
        "agent",
        "thought_level",
        "workdir",
        "prompt_json",
        "template_name",
        "template_json",
        "created_at",
    ):
        assert name in columns
    # The per-session index is created
    async with conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND name = 'idx_queued_tasks_session'"
    ) as cursor:
        assert await cursor.fetchone() is not None
    # Existing data untouched (the v5 turn row is still there as-is)
    async with conn.execute("SELECT turn_id, status FROM turns") as cursor:
        assert [tuple(row) for row in await cursor.fetchall()] == [("tn_v5", "completed")]
    # Idempotent: a second init_schema changes nothing
    await db.init_schema()
    assert await read_schema_version(path) == SCHEMA_VERSION
    await db.close()


@pytest.mark.asyncio
async def test_v6_migration_adds_model_columns(tmp_path: Path) -> None:
    """v6 -> v7 (Issue #21): four nullable model columns added (sessions.default_model /
    turns.model / jobs.model / queued_tasks.model), existing rows preserved as-is
    (new columns NULL), and a second startup is idempotent."""
    path = tmp_path / "v6.db"
    await _make_v6_db(path)
    db = Database(path)
    await db.connect()
    await db.init_schema()
    conn = db.connection
    assert await read_schema_version(path) == SCHEMA_VERSION
    assert "default_model" in await _columns(conn, "sessions")
    assert "model" in await _columns(conn, "turns")
    assert "model" in await _columns(conn, "jobs")
    assert "model" in await _columns(conn, "queued_tasks")
    # Existing rows untouched, new columns default to NULL
    async with conn.execute(
        "SELECT default_model FROM sessions WHERE session_id = 'cs_v6'"
    ) as cursor:
        assert (await cursor.fetchone())[0] is None
    async with conn.execute("SELECT model FROM turns WHERE turn_id = 'tn_v6'") as cursor:
        assert (await cursor.fetchone())[0] is None
    # The new columns are writable and readable
    await conn.execute("UPDATE sessions SET default_model = 'p/m1' WHERE session_id = 'cs_v6'")
    await conn.execute("UPDATE turns SET model = 'p/m1' WHERE turn_id = 'tn_v6'")
    await conn.commit()
    async with conn.execute(
        "SELECT default_model FROM sessions WHERE session_id = 'cs_v6'"
    ) as cursor:
        assert (await cursor.fetchone())[0] == "p/m1"
    # Idempotent: a second init_schema changes nothing
    await db.init_schema()
    assert await read_schema_version(path) == SCHEMA_VERSION
    await db.close()


# v7 DDL of tool_calls (without the subagent column — schema v8 adds it;
# the remaining tables are created by init_schema's full schema with IF NOT EXISTS)
_V7_TOOL_CALLS_DDL = """
CREATE TABLE tool_calls (
    turn_id       TEXT NOT NULL,
    tool_call_id  TEXT NOT NULL,
    session_id    TEXT NOT NULL,
    title         TEXT,
    name          TEXT,
    kind          TEXT,
    action        TEXT,
    targets_json  TEXT,
    status        TEXT,
    background    INTEGER NOT NULL DEFAULT 0,
    content_json  TEXT,
    locations_json TEXT,
    raw_json      TEXT,
    started_at    TEXT,
    ended_at      TEXT,
    PRIMARY KEY (turn_id, tool_call_id)
);
"""


async def _make_v7_db(path: Path) -> None:
    """Build a v7-shaped database (tool_calls without the subagent column) with existing data.

    Also seeds the implicit _main job and one event with job attribution (used by
    the v8->v9 step backfill assertion).
    """
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(_V6_SCHEMA)
        await conn.executescript(_V7_TOOL_CALLS_DDL)
        await conn.execute(
            "CREATE TABLE events ("
            " seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL UNIQUE,"
            " turn_id TEXT NOT NULL, session_id TEXT NOT NULL, event TEXT NOT NULL,"
            " ts TEXT NOT NULL, payload_json TEXT NOT NULL, job_id TEXT)"
        )
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '7')")
        await conn.execute(
            "INSERT INTO sessions(session_id, title, default_provider, default_workdir,"
            " created_at, updated_at) VALUES ('cs_v7', 'session', 'fake', '/w', 't1', 't1')"
        )
        await conn.execute(
            "INSERT INTO turns(turn_id, session_id, provider, workdir, prompt_json,"
            " status, created_at) VALUES ('tn_v7', 'cs_v7', 'fake', '/w', '[]',"
            " 'completed', 't1')"
        )
        await conn.execute(
            "INSERT INTO jobs(job_id, turn_id, session_id, step_id, seq, provider,"
            " workdir, prompt_json, status, created_at)"
            " VALUES ('jb_v7', 'tn_v7', 'cs_v7', '_main', 1, 'fake', '/w', '[]',"
            " 'completed', 't1')"
        )
        await conn.execute(
            "INSERT INTO tool_calls(turn_id, tool_call_id, session_id, name, status,"
            " started_at) VALUES ('tn_v7', 'call_1', 'cs_v7', 'read_file', 'completed', 't2')"
        )
        await conn.execute(
            "INSERT INTO events(event_id, turn_id, session_id, event, ts, payload_json,"
            " job_id) VALUES ('ev_v7', 'tn_v7', 'cs_v7', 'tool_call', 't2', '{}', 'jb_v7')"
        )
        await conn.commit()


@pytest.mark.asyncio
async def test_v8_migration_drops_tool_calls_and_backfills_step(tmp_path: Path) -> None:
    """Test that v8 migration drops tool calls and backfills step."""
    path = tmp_path / "v7.db"
    await _make_v7_db(path)
    db = Database(path)
    await db.connect()
    await db.init_schema()
    conn = db.connection
    assert await read_schema_version(path) == SCHEMA_VERSION

    assert "step_id" in await _columns(conn, "events")
    async with conn.execute("SELECT step_id FROM events WHERE event_id = 'ev_v7'") as cursor:
        assert (await cursor.fetchone())[0] == "_main"

    async with conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'tool_calls'"
    ) as cursor:
        assert await cursor.fetchone() is None

    async with conn.execute("SELECT COUNT(*) FROM turns") as cursor:
        assert (await cursor.fetchone())[0] == 1
    # Idempotent: a second init_schema changes nothing
    await db.init_schema()
    assert await read_schema_version(path) == SCHEMA_VERSION
    await db.close()


@pytest.mark.asyncio
async def test_fresh_db_is_latest(tmp_path: Path) -> None:
    """A fresh database is created directly at the latest schema (schema_version=9 + the v4
    wait columns, the v7 model columns, and the v9 events.step_id column; the tool_calls
    table no longer exists)."""
    path = tmp_path / "fresh.db"
    db = Database(path)
    await db.connect()
    await db.init_schema()
    names = await _table_names(db.connection)
    assert (set(OLD_TABLES) - {"tool_calls"}) | set(NEW_TABLES) <= names
    assert "tool_calls" not in names
    async with db.connection.execute(
        "SELECT name FROM sqlite_master"
        " WHERE type = 'index' AND name = 'idx_job_transitions_turn_job'"
    ) as cursor:
        assert await cursor.fetchone() is not None
    assert await read_schema_version(path) == SCHEMA_VERSION
    job_columns = await _columns(db.connection, "jobs")
    turn_columns = await _columns(db.connection, "turns")
    session_columns = await _columns(db.connection, "sessions")
    queue_columns = await _columns(db.connection, "queued_tasks")
    event_columns = await _columns(db.connection, "events")
    assert "wait_kind" in job_columns
    assert "waiting_request_json" in job_columns
    assert "resumed_from" in turn_columns
    assert "model" in job_columns
    assert "model" in turn_columns
    assert "model" in queue_columns
    assert "default_model" in session_columns
    assert "step_id" in event_columns
    # schema v23: the step kind column and the execution record table
    assert "step_type" in job_columns
    assert "job_execution_records" in names
    await db.close()


@pytest.mark.asyncio
async def test_v1_migration_preserves_data(tmp_path: Path) -> None:
    """v1 -> v2: turns / bindings row counts and content match, new columns take defaults, provider is nullable."""
    path = tmp_path / "v1.db"
    original = await _make_v1_db(path)
    db = Database(path)
    await db.connect()
    await db.init_schema()
    conn = db.connection
    assert await read_schema_version(path) == SCHEMA_VERSION
    assert set(NEW_TABLES) <= await _table_names(conn)
    # turns: row count and old row content match column by column; new columns take defaults
    async with conn.execute("SELECT * FROM turns ORDER BY turn_id") as cursor:
        keys = [d[0] for d in cursor.description]
        rows = await cursor.fetchall()
    assert len(rows) == len(original["turns"])
    for row, old in zip(rows, original["turns"], strict=True):
        got = dict(zip(keys, row, strict=True))
        want = dict(zip(keys[:21], old, strict=True))
        for key in keys[:21]:
            assert got[key] == want[key], f"column {key} differs after migration"
        assert got["mode"] == "single"
        assert got["template_name"] is None
        assert got["template_json"] is None
        assert got["response_text"] is None
    assert "mode" in keys and "response_text" in keys
    # bindings: existing rows get conversation='main', row counts match
    async with conn.execute(
        "SELECT session_id, provider, agent_session_id, updated_at, conversation"
        " FROM bindings ORDER BY provider"
    ) as cursor:
        binding_rows = [tuple(row) for row in await cursor.fetchall()]
    assert binding_rows == [
        ("cs_a", "fake", "ag_1", "t1", "main"),
        ("cs_a", "other", "ag_2", "t2", "main"),
    ]
    # The new primary key allows the same (session, provider) in different slots
    await conn.execute(
        "INSERT INTO bindings VALUES ('cs_a', 'fake', 'ag_slot', 't3', 'step_archer')"
    )
    # The provider column is nullable (the storage premise of orchestrated turns)
    await conn.execute(
        "INSERT INTO turns(turn_id, session_id, provider, workdir, prompt_json,"
        " status, created_at) VALUES ('tn_orch', 'cs_a', NULL, '/w', '[]',"
        " 'completed', 't9')"
    )
    # messages / events have a job_id column
    assert "job_id" in await _columns(conn, "messages")
    assert "job_id" in await _columns(conn, "events")
    await db.close()


@pytest.mark.asyncio
async def test_v1_migration_idempotent(tmp_path: Path) -> None:
    """Migration idempotency: after the upgrade, a second startup leaves the version and the data unchanged."""
    path = tmp_path / "v1.db"
    await _make_v1_db(path)
    db = Database(path)
    await db.connect()
    await db.init_schema()
    await db.close()
    async with aiosqlite.connect(path) as conn:
        names_before = await _table_names(conn)
        async with conn.execute("SELECT COUNT(*) FROM turns") as cursor:
            turns_before = (await cursor.fetchone())[0]
        async with conn.execute("SELECT COUNT(*) FROM bindings") as cursor:
            bindings_before = (await cursor.fetchone())[0]
        async with conn.execute("SELECT COUNT(*) FROM messages") as cursor:
            messages_before = (await cursor.fetchone())[0]
    # Second startup
    db2 = Database(path)
    await db2.connect()
    await db2.init_schema()
    conn = db2.connection
    assert await read_schema_version(path) == SCHEMA_VERSION
    assert await _table_names(conn) == names_before
    async with conn.execute("SELECT COUNT(*) FROM turns") as cursor:
        assert (await cursor.fetchone())[0] == turns_before
    async with conn.execute("SELECT COUNT(*) FROM bindings") as cursor:
        assert (await cursor.fetchone())[0] == bindings_before
    async with conn.execute("SELECT COUNT(*) FROM messages") as cursor:
        assert (await cursor.fetchone())[0] == messages_before
    await db2.close()


@pytest.mark.asyncio
async def test_v1_migration_failure_leaves_db_intact(tmp_path: Path, monkeypatch) -> None:
    """A migration failure midway: the transaction rolls back as a whole, the database stays as v1,
    and the next startup can migrate successfully again.

    Raising during "DROP TABLE turns" simulates a crash halfway through the copy —
    if the migration were not wrapped in a transaction, turns would already be
    dropped and the RENAME not executed, and the database would be corrupted.
    """
    path = tmp_path / "v1.db"
    await _make_v1_db(path)
    db = Database(path)
    await db.connect()
    conn = db.connection
    original_execute = type(conn).execute

    def fail_on_drop(self, sql, *args, **kwargs):  # type: ignore[no-untyped-def]
        if sql.startswith("DROP TABLE turns"):
            raise RuntimeError("simulated mid-migration failure")
        return original_execute(self, sql, *args, **kwargs)

    monkeypatch.setattr(type(conn), "execute", fail_on_drop)
    with pytest.raises(RuntimeError, match="simulated mid-migration failure"):
        await db.init_schema()
    monkeypatch.undo()
    # The database is not corrupted: the turns table still exists, the data is intact, the version is still 1
    async with conn.execute("SELECT COUNT(*) FROM turns") as cursor:
        assert (await cursor.fetchone())[0] == 2
    async with conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'bindings_v2'"
    ) as cursor:
        assert await cursor.fetchone() is None  # the half-finished table was rolled back
    assert await read_schema_version(path) == 1
    await db.close()
    # Next startup: the migration succeeds again, the data upgrades intact to v2
    db2 = Database(path)
    await db2.connect()
    await db2.init_schema()
    assert await read_schema_version(path) == SCHEMA_VERSION
    async with db2.connection.execute("SELECT COUNT(*) FROM turns") as cursor:
        assert (await cursor.fetchone())[0] == 2
    await db2.close()


@pytest.mark.asyncio
async def test_messages_dedup_index_includes_job_id(tmp_path: Path) -> None:
    """Schema v3 regression (found in C4 e2e): the dedup unique index includes job_id.

    - Identical (turn_id, message_id, role, subagent) from different jobs coexist (inside an
      orchestrated turn each agent session generates message_ids independently and attribution
      by job prevents overwriting);
    - duplicates with the same job_id are still rejected (IntegrityError);
    - NULL job_id keeps the old behavior: same-key duplicates are still rejected.
    """
    path = tmp_path / "v3.db"
    db = Database(path)
    await db.connect()
    await db.init_schema()
    conn = db.connection
    turn_id = "tn_x"

    async def insert(message_id: str, job_id: str | None) -> None:
        await conn.execute(
            "INSERT INTO messages(turn_id, session_id, message_id, role, origin,"
            " content_json, content_text, started_at, job_id)"
            " VALUES (?, 'cs_x', ?, 'assistant', 'agent', '[]', 'T', 't', ?)",
            (turn_id, message_id, job_id),
        )

    # Different jobs: the same message_id coexists
    await insert("m_1", "jb_a")
    await insert("m_1", "jb_b")
    # Same job: duplicates rejected
    with pytest.raises(aiosqlite.IntegrityError):
        await insert("m_1", "jb_a")
    # NULL job_id: duplicates still rejected (old behavior unchanged)
    await insert("m_null", None)
    with pytest.raises(aiosqlite.IntegrityError):
        await insert("m_null", None)
    # The index definition normalizes job_id
    async with conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = 'idx_messages_dedup'"
    ) as cursor:
        sql = (await cursor.fetchone())[0]
    assert "ifnull(job_id" in sql
    await db.close()


@pytest.mark.asyncio
async def test_v1_upgrade_rebuilds_dedup_index_with_job_id(tmp_path: Path) -> None:
    """After the v1 upgrade, idx_messages_dedup is rebuilt in the form including ifnull(job_id (suggestion 3)."""
    path = tmp_path / "v1.db"
    await _make_v1_db(path)
    db = Database(path)
    await db.connect()
    await db.init_schema()
    async with db.connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = 'idx_messages_dedup'"
    ) as cursor:
        sql = (await cursor.fetchone())[0]
    assert "ifnull(job_id" in sql
    await db.close()


@pytest.mark.asyncio
async def test_v3_migration_adds_three_columns(tmp_path: Path) -> None:
    """v3 -> v4: three nullable columns added, existing rows preserved as-is, new columns NULL (the default)."""
    path = tmp_path / "v3.db"
    await _make_v3_db(path)
    db = Database(path)
    await db.connect()
    await db.init_schema()
    conn = db.connection
    assert await read_schema_version(path) == SCHEMA_VERSION
    job_columns = await _columns(conn, "jobs")
    turn_columns = await _columns(conn, "turns")
    assert "wait_kind" in job_columns
    assert "waiting_request_json" in job_columns
    assert "resumed_from" in turn_columns
    # Existing rows untouched, new columns default to NULL
    async with conn.execute(
        "SELECT status, wait_kind, waiting_request_json FROM jobs WHERE job_id = 'jb_v3'"
    ) as cursor:
        job_row = await cursor.fetchone()
    assert tuple(job_row) == ("completed", None, None)
    async with conn.execute(
        "SELECT status, resumed_from FROM turns WHERE turn_id = 'tn_v3'"
    ) as cursor:
        turn_row = await cursor.fetchone()
    assert tuple(turn_row) == ("completed", None)
    # The new columns are writable and readable (used by later phases to write the wait type and the resume source)
    await conn.execute(
        "UPDATE jobs SET wait_kind = 'agent_question', waiting_request_json = ?"
        " WHERE job_id = 'jb_v3'",
        ('{"kind":"question","title":"need continue moss brook orchid oak"}',),
    )
    await conn.execute("UPDATE turns SET resumed_from = 'tn_prev' WHERE turn_id = 'tn_v3'")
    await conn.commit()
    async with conn.execute(
        "SELECT wait_kind, waiting_request_json FROM jobs WHERE job_id = 'jb_v3'"
    ) as cursor:
        assert tuple(await cursor.fetchone()) == (
            "agent_question",
            '{"kind":"question","title":"need continue moss brook orchid oak"}',
        )
    async with conn.execute("SELECT resumed_from FROM turns WHERE turn_id = 'tn_v3'") as cursor:
        assert (await cursor.fetchone())[0] == "tn_prev"
    await db.close()


@pytest.mark.asyncio
async def test_v3_migration_idempotent(tmp_path: Path) -> None:
    """Migration idempotency: a second startup adds no duplicate columns; the version and the existing data are unchanged."""
    path = tmp_path / "v3.db"
    await _make_v3_db(path)
    db = Database(path)
    await db.connect()
    await db.init_schema()
    job_columns = await _columns(db.connection, "jobs")
    turn_columns = await _columns(db.connection, "turns")
    await db.close()
    # Second startup
    db2 = Database(path)
    await db2.connect()
    await db2.init_schema()
    conn = db2.connection
    assert await read_schema_version(path) == SCHEMA_VERSION
    assert await _columns(conn, "jobs") == job_columns
    assert await _columns(conn, "turns") == turn_columns
    # Each column appears exactly once (no duplicate column additions)
    assert len(job_columns) == len(set(job_columns))
    assert len(turn_columns) == len(set(turn_columns))
    async with conn.execute("SELECT COUNT(*) FROM jobs") as cursor:
        assert (await cursor.fetchone())[0] == 1
    async with conn.execute("SELECT COUNT(*) FROM turns") as cursor:
        assert (await cursor.fetchone())[0] == 1
    await db2.close()


@pytest.mark.asyncio
async def test_v1_upgrade_also_gets_three_columns(tmp_path: Path) -> None:
    """A v1 database upgraded all the way to v4 also gets the three columns (after the v1->v2 table rebuild, the v3->v4 column additions fill them in)."""
    path = tmp_path / "v1.db"
    await _make_v1_db(path)
    db = Database(path)
    await db.connect()
    await db.init_schema()
    conn = db.connection
    assert await read_schema_version(path) == SCHEMA_VERSION
    job_columns = await _columns(conn, "jobs")
    turn_columns = await _columns(conn, "turns")
    assert "wait_kind" in job_columns
    assert "waiting_request_json" in job_columns
    assert "resumed_from" in turn_columns
    # Existing turn rows are still there, new columns are NULL
    async with conn.execute("SELECT COUNT(*) FROM turns") as cursor:
        assert (await cursor.fetchone())[0] == 2
    async with conn.execute("SELECT COUNT(*) FROM turns WHERE resumed_from IS NOT NULL") as cursor:
        assert (await cursor.fetchone())[0] == 0
    await db.close()


@pytest.mark.asyncio
async def test_migrated_db_columns_match_fresh_db(tmp_path: Path) -> None:
    """The column order of an upgraded database matches a fresh database (both append new columns following the same schema)."""
    fresh_path = tmp_path / "fresh.db"
    fresh = Database(fresh_path)
    await fresh.connect()
    await fresh.init_schema()
    fresh_jobs = await _columns(fresh.connection, "jobs")
    fresh_turns = await _columns(fresh.connection, "turns")
    await fresh.close()

    migrated_path = tmp_path / "v3.db"
    await _make_v3_db(migrated_path)
    migrated = Database(migrated_path)
    await migrated.connect()
    await migrated.init_schema()
    assert await _columns(migrated.connection, "jobs") == fresh_jobs
    assert await _columns(migrated.connection, "turns") == fresh_turns
    await migrated.close()


# v22 DDL of the jobs table (without the step_type column — schema v23 adds it;
# the remaining tables are created by init_schema's full schema with IF NOT EXISTS)
_V22_JOBS_DDL = """
CREATE TABLE jobs (
    job_id              TEXT PRIMARY KEY,
    turn_id             TEXT NOT NULL,
    session_id          TEXT NOT NULL,
    kind                TEXT NOT NULL DEFAULT 'step',
    step_id             TEXT NOT NULL,
    iteration           INTEGER NOT NULL DEFAULT 1,
    seq                 INTEGER NOT NULL,
    provider            TEXT NOT NULL,
    agent               TEXT,
    workdir             TEXT NOT NULL,
    conversation        TEXT,
    thought_level       TEXT,
    prompt_json         TEXT NOT NULL,
    prompt_history_json TEXT,
    format_retry_count  INTEGER NOT NULL DEFAULT 0,
    status              TEXT NOT NULL,
    stop_reason         TEXT,
    exit_code           INTEGER,
    error_code          TEXT,
    error_message       TEXT,
    baton_instance      TEXT,
    baton_version       TEXT,
    agent_session_id    TEXT,
    usage_json          TEXT,
    duration_ms         INTEGER,
    created_at          TEXT NOT NULL,
    started_at          TEXT,
    finished_at         TEXT,
    wait_kind           TEXT,
    waiting_request_json TEXT,
    model               TEXT,
    inputs_json        TEXT,
    attempt_no         INTEGER,
    previous_job_id    TEXT
);
"""


async def _make_v22_db(path: Path) -> None:
    """Build a v22-shaped database (jobs without the step_type column, no
    job_execution_records table) with existing data."""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(_V22_JOBS_DDL)
        await conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '22')")
        await conn.execute(
            "INSERT INTO jobs(job_id, turn_id, session_id, kind, step_id, iteration,"
            " seq, provider, workdir, prompt_json, status, created_at)"
            " VALUES ('jb_v22', 'tn_v22', 'cs_v22', 'step', 's1', 1, 1, 'fake', '/w',"
            " '[]', 'completed', 't1')"
        )
        await conn.commit()


@pytest.mark.asyncio
async def test_v23_migration_adds_step_type_and_execution_records(tmp_path: Path) -> None:
    """v22 -> v23: jobs gains the nullable step_type column and the
    job_execution_records table is created; existing rows keep step_type NULL
    (the reader falls back to the turn's template snapshot), and a second
    startup is idempotent."""
    path = tmp_path / "v22.db"
    await _make_v22_db(path)
    db = Database(path)
    await db.connect()
    await db.init_schema()
    conn = db.connection
    assert await read_schema_version(path) == SCHEMA_VERSION
    # The column exists and the legacy row reads NULL (never guessed from the provider)
    assert "step_type" in await _columns(conn, "jobs")
    async with conn.execute(
        "SELECT kind, step_id, step_type FROM jobs WHERE job_id = 'jb_v22'"
    ) as cursor:
        assert tuple(await cursor.fetchone()) == ("step", "s1", None)
    # The record table exists with the contract shape (the unique key on
    # (job_id, record_index) makes the addressing exact)
    assert "job_execution_records" in await _table_names(conn)
    columns = await _columns(conn, "job_execution_records")
    for name in ("id", "job_id", "record_index", "record_type", "created_at", "payload_json"):
        assert name in columns
    async with conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'job_execution_records'"
    ) as cursor:
        ddl = (await cursor.fetchone())[0]
    # The unique key makes the (job_id, record_index) addressing exact; the
    # foreign key keeps every record owned by an existing job (so a record
    # always follows its job's session retention)
    assert "UNIQUE" in ddl and "job_id" in ddl and "record_index" in ddl
    assert "REFERENCES jobs" in ddl
    # The column is writable and readable (used by later phases at job creation)
    await conn.execute("UPDATE jobs SET step_type = 'human' WHERE job_id = 'jb_v22'")
    await conn.commit()
    async with conn.execute("SELECT step_type FROM jobs WHERE job_id = 'jb_v22'") as cursor:
        assert (await cursor.fetchone())[0] == "human"
    # Idempotent: a second init_schema changes nothing
    await db.init_schema()
    assert await read_schema_version(path) == SCHEMA_VERSION
    job_columns = await _columns(conn, "jobs")
    assert len(job_columns) == len(set(job_columns))
    await db.close()


@pytest.mark.asyncio
async def test_v16_to_v17_adds_consume_columns(tmp_path: Path) -> None:
    """Test that v16 to v17 adds consume columns."""
    path = tmp_path / "v16.db"
    import aiosqlite

    async with aiosqlite.connect(path) as conn:
        await conn.executescript(
            """
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO meta(key, value) VALUES ('schema_version', '16');
            CREATE TABLE artifacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                turn_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                name TEXT NOT NULL,
                job_id TEXT NOT NULL,
                formatted INTEGER NOT NULL DEFAULT 0,
                format_json TEXT,
                update_mode TEXT NOT NULL DEFAULT 'overwrite',
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE (turn_id, name)
            );
            INSERT INTO artifacts(turn_id, session_id, name, job_id, formatted,
                update_mode, content, created_at)
                VALUES ('t1', 's1', 'plan', 'j1', 0, 'overwrite', 'old data', '2026-01-01T00:00:00Z');
            CREATE TABLE jobs (
                job_id TEXT PRIMARY KEY, turn_id TEXT NOT NULL, session_id TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'step', step_id TEXT NOT NULL,
                iteration INTEGER NOT NULL DEFAULT 1, seq INTEGER NOT NULL,
                provider TEXT NOT NULL, agent TEXT, workdir TEXT NOT NULL,
                conversation TEXT, thought_level TEXT, prompt_json TEXT NOT NULL,
                prompt_history_json TEXT, format_retry_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL, created_at TEXT NOT NULL
            );
            """
        )
        await conn.commit()

    db = Database(path)
    await db.connect()
    await db.init_schema()
    conn = db.connection
    assert await read_schema_version(path) == SCHEMA_VERSION
    artifact_columns = await _columns(conn, "artifacts")
    assert {"consume", "consumed_cohort", "consumed_at", "version"} <= set(artifact_columns)
    assert "inputs_json" in (await _columns(conn, "jobs"))
    async with conn.execute(
        "SELECT content, consume, consumed_cohort, version FROM artifacts WHERE name = 'plan'"
    ) as cursor:
        content, consume, consumed_cohort, version = await cursor.fetchone()
    assert content == "old data"
    assert consume == "always"
    assert consumed_cohort is None
    assert version

    await db.init_schema()
    assert await read_schema_version(path) == SCHEMA_VERSION
    await db.close()


@pytest.mark.asyncio
async def test_v24_migration_preserves_existing_activations(tmp_path: Path) -> None:
    path = tmp_path / "v23.db"
    # Build the old layout directly; older SQLite releases cannot drop columns.
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(_SCHEMA_SQL.replace("    conversation   TEXT,\n", ""))
        await conn.execute("DROP TABLE conversation_heads")
        await conn.execute("DROP TABLE sub_template_histories")
        await conn.execute("INSERT INTO meta(key,value) VALUES ('schema_version','23')")
        await conn.execute(
            "INSERT INTO job_activations(turn_id,seq,wave_seq,source_job_id,target_step_id,state,created_at) VALUES ('t',1,1,'j','work','pending','now')"
        )
        await conn.commit()
    db = Database(path)
    await db.connect()
    try:
        await db.init_schema()
        async with db.connection.execute(
            "SELECT target_step_id,conversation FROM job_activations"
        ) as cursor:
            row = await cursor.fetchone()
            assert tuple(row) == ("work", None)
        assert await read_schema_version(path) == SCHEMA_VERSION
        await db.init_schema()
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_v28_migration_adds_input_storage_and_preserves_artifacts(tmp_path: Path) -> None:
    path = tmp_path / "v27.db"

    schema_v27 = _SCHEMA_SQL
    schema_changes = (
        (
            """    auto_choose_enabled INTEGER NOT NULL DEFAULT 0,
    -- schema v28: the exact source of this turn's startup input. NULL means
    -- the row predates the source protocol.
    input_source      TEXT,
    -- schema v28: the turn whose startup blocks are the task's unchanged
    -- original requirement. NULL on old and non-orchestration rows.
    original_requirement_turn_id TEXT,
    -- schema v30: the live timing state and the completed timing summary.
    timing_state_json  TEXT,
    timing_json        TEXT
""",
            "    auto_choose_enabled INTEGER NOT NULL DEFAULT 0\n",
        ),
        (
            """    -- A built-in turn artifact has no producing job.
    job_id      TEXT,
""",
            "    job_id      TEXT NOT NULL,\n",
        ),
        (
            """    consumed_at      TEXT,
    -- schema v28: the turn that owns the source blocks of a built-in artifact.
    source_turn_id    TEXT,
""",
            "    consumed_at      TEXT,\n",
        ),
        (
            """-- schema v28: the paths selected when an orchestration turn starts. The
-- receiving activation is written once after the first agent on that path is
-- known; provider retries reuse the same activation.
CREATE TABLE IF NOT EXISTS turn_startup_paths (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id             TEXT NOT NULL,
    path_index          INTEGER NOT NULL,
    path_json           TEXT NOT NULL,
    input_activation_id INTEGER,
    created_at          TEXT NOT NULL,
    UNIQUE (turn_id, path_index)
);
CREATE INDEX IF NOT EXISTS idx_turn_startup_paths_turn
    ON turn_startup_paths(turn_id, path_index);

""",
            "",
        ),
        (
            """    auto_choose_enabled INTEGER NOT NULL DEFAULT 0,
    -- schema v28: user / system for new rows; NULL on rows queued before v28.
    input_source    TEXT
""",
            "    auto_choose_enabled INTEGER NOT NULL DEFAULT 0\n",
        ),
    )
    for current, previous in schema_changes:
        assert schema_v27.count(current) == 1
        schema_v27 = schema_v27.replace(current, previous, 1)

    async with aiosqlite.connect(path) as conn:
        await conn.executescript(schema_v27)
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '27')")
        await conn.execute(
            "INSERT INTO artifacts(turn_id, session_id, name, job_id, content, created_at,"
            " version, consume) VALUES ('tn_old', 'cs_old', 'plan', 'jb_old', 'saved',"
            " 'now', 'version-old', 'always')"
        )
        await conn.commit()
        assert "request_id" in await _columns(conn, "messages")
        assert "input_source" not in await _columns(conn, "turns")
        assert "original_requirement_turn_id" not in await _columns(conn, "turns")

    migrated = Database(path)
    await migrated.connect()
    try:
        await migrated.init_schema()
        assert await read_schema_version(path) == SCHEMA_VERSION
        assert {"input_source", "original_requirement_turn_id"} <= set(
            await _columns(migrated.connection, "turns")
        )
        assert "input_source" in await _columns(migrated.connection, "queued_tasks")
        artifact_columns = await _columns(migrated.connection, "artifacts")
        assert "source_turn_id" in artifact_columns
        async with migrated.connection.execute("PRAGMA table_info(artifacts)") as cursor:
            by_name = {row[1]: row for row in await cursor.fetchall()}
        assert by_name["job_id"][3] == 0
        async with migrated.connection.execute(
            "SELECT content, job_id, source_turn_id FROM artifacts WHERE name = 'plan'"
        ) as cursor:
            assert tuple(await cursor.fetchone()) == ("saved", "jb_old", None)
        assert "turn_startup_paths" in {
            row[0]
            for row in await (
                await migrated.connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            ).fetchall()
        }
        store = Store(migrated.connection, migrated.txn_connection)
        await store.insert_session(
            session_id="cs_new",
            default_workdir="/work",
            created_at="now",
        )
        await store.insert_turn(
            turn_id="tn_new",
            session_id="cs_new",
            provider="codex",
            agent=None,
            workdir="/work",
            prompt_blocks=[{"type": "text", "text": "new task"}],
            status="pending",
            created_at="now",
            mode="orchestrated",
            original_requirement_turn_id="tn_new",
            startup_paths=[["entry"]],
        )
        inserted_turn = await store.get_turn("tn_new")
        assert inserted_turn is not None
        assert inserted_turn["input_source"] == "user"
        assert inserted_turn["original_requirement_turn_id"] == "tn_new"
        async with migrated.connection.execute(
            "SELECT job_id, source_turn_id FROM artifacts"
            " WHERE turn_id = 'tn_new' AND name = 'OriginalRequirement'"
        ) as cursor:
            assert tuple(await cursor.fetchone()) == (None, "tn_new")
        await store.insert_queued_task(
            queue_id="qu_new",
            session_id="cs_new",
            workdir="/work",
            prompt_blocks=[{"type": "text", "text": "queued task"}],
            created_at="now",
            input_source="system",
        )
        queued = await store.get_queued_task("qu_new")
        assert queued is not None
        assert queued["input_source"] == "system"
        await migrated.init_schema()
    finally:
        await migrated.close()


@pytest.mark.asyncio
async def test_v29_migration_adds_output_failed(tmp_path: Path) -> None:
    """v28 -> v29 adds jobs.output_failed (Issue #282); existing rows read as not failed."""
    path = tmp_path / "v28.db"

    schema_v28 = _SCHEMA_SQL
    current = """    -- and on rows written before this schema.
    step_type          TEXT,
    -- schema v29: the step's output processing (structured extraction and the
    -- structured artifact writes) did not complete after the agent finished.
    -- 1 = failed, 0 / unset = not failed. Written once at the failure location
    -- in the engine; the agent's own successful exit (status / stop_reason /
    -- exit_code) stays unchanged. The resume judgment reads this flag: such a
    -- job does not count as the step's goal being reached.
    output_failed      INTEGER NOT NULL DEFAULT 0,
    -- schema v31: changes for every new wait, so a delayed answer cannot
    -- answer a later request made by the same job.
    waiting_revision   TEXT
"""
    previous = """    -- and on rows written before this schema.
    step_type          TEXT
"""
    assert schema_v28.count(current) == 1
    schema_v28 = schema_v28.replace(current, previous, 1)

    async with aiosqlite.connect(path) as conn:
        await conn.executescript(schema_v28)
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '28')")
        await conn.execute(
            "INSERT INTO jobs(job_id, turn_id, session_id, step_id, seq, provider, workdir,"
            " prompt_json, status, created_at) VALUES"
            " ('jb_old', 'tn_old', 'cs_old', 'a', 1, 'fake', '/work', '{}', 'completed', 'now')"
        )
        await conn.commit()
        assert "output_failed" not in await _columns(conn, "jobs")

    migrated = Database(path)
    await migrated.connect()
    try:
        await migrated.init_schema()
        assert await read_schema_version(path) == SCHEMA_VERSION == 31
        assert "output_failed" in await _columns(migrated.connection, "jobs")
        async with migrated.connection.execute(
            "SELECT status, output_failed FROM jobs WHERE job_id = 'jb_old'"
        ) as cursor:
            assert tuple(await cursor.fetchone()) == ("completed", 0)
        # A second startup changes nothing (idempotent)
        await migrated.init_schema()
    finally:
        await migrated.close()


@pytest.mark.asyncio
async def test_v30_migration_adds_timing_columns_and_archive_identity(tmp_path: Path) -> None:
    """v29 -> v30 adds five nullable columns and the partial unique index."""
    path = tmp_path / "v29.db"
    schema_v29 = _SCHEMA_SQL
    schema_v29 = schema_v29.replace(
        "    original_requirement_turn_id TEXT,\n"
        "    -- schema v30: the live timing state and the completed timing summary.\n"
        "    timing_state_json  TEXT,\n"
        "    timing_json        TEXT\n",
        "    original_requirement_turn_id TEXT\n",
        1,
    )
    schema_v29 = schema_v29.replace(
        "    usage_json           TEXT,\n"
        "    turn_id              TEXT,\n"
        "    timing_json          TEXT,\n"
        "    provider_usage_json  TEXT\n",
        "    usage_json TEXT\n",
        1,
    )

    async with aiosqlite.connect(path) as conn:
        await conn.executescript(schema_v29)
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '29')")
        await conn.execute(
            "INSERT INTO turns(turn_id, session_id, workdir, prompt_json, status, created_at)"
            " VALUES ('tn_old', 'cs_old', '/work', '[]', 'completed', 'now')"
        )
        await conn.execute(
            "INSERT INTO stats_turns_archive(created_at, status, provider, usage_json)"
            " VALUES ('one', 'completed', 'fake', NULL),"
            " ('two', 'completed', 'fake', NULL)"
        )
        await conn.commit()

    migrated = Database(path)
    await migrated.connect()
    try:
        await migrated.init_schema()
        assert await read_schema_version(path) == SCHEMA_VERSION == 31
        assert {"timing_state_json", "timing_json"} <= set(
            await _columns(migrated.connection, "turns")
        )
        assert {"turn_id", "timing_json", "provider_usage_json"} <= set(
            await _columns(migrated.connection, "stats_turns_archive")
        )
        async with migrated.connection.execute(
            "SELECT timing_state_json, timing_json FROM turns WHERE turn_id = 'tn_old'"
        ) as cursor:
            assert tuple(await cursor.fetchone()) == (None, None)
        async with migrated.connection.execute(
            "SELECT COUNT(*) FROM stats_turns_archive WHERE turn_id IS NULL"
        ) as cursor:
            assert (await cursor.fetchone())[0] == 2
        await migrated.connection.execute(
            "INSERT INTO stats_turns_archive(created_at, turn_id) VALUES ('three', 'tn_x')"
        )
        with pytest.raises(aiosqlite.IntegrityError):
            await migrated.connection.execute(
                "INSERT INTO stats_turns_archive(created_at, turn_id) VALUES ('four', 'tn_x')"
            )
        await migrated.init_schema()
    finally:
        await migrated.close()


@pytest.mark.asyncio
async def test_v31_migration_adds_waiting_revision(tmp_path: Path) -> None:
    """v30 -> v31 adds the nullable per-wait revision without changing old jobs."""
    path = tmp_path / "v30.db"
    schema_v30 = _SCHEMA_SQL.replace(
        "    output_failed      INTEGER NOT NULL DEFAULT 0,\n"
        "    -- schema v31: changes for every new wait, so a delayed answer cannot\n"
        "    -- answer a later request made by the same job.\n"
        "    waiting_revision   TEXT\n",
        "    output_failed      INTEGER NOT NULL DEFAULT 0\n",
        1,
    )
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(schema_v30)
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '30')")
        await conn.execute(
            "INSERT INTO jobs(job_id, turn_id, session_id, step_id, seq, provider, workdir,"
            " prompt_json, status, created_at) VALUES"
            " ('jb_old', 'tn_old', 'cs_old', 'a', 1, 'fake', '/work', '{}', 'completed', 'now')"
        )
        await conn.commit()

    migrated = Database(path)
    await migrated.connect()
    try:
        await migrated.init_schema()
        assert await read_schema_version(path) == SCHEMA_VERSION == 31
        assert "waiting_revision" in await _columns(migrated.connection, "jobs")
        async with migrated.connection.execute(
            "SELECT waiting_revision FROM jobs WHERE job_id='jb_old'"
        ) as cursor:
            assert (await cursor.fetchone())[0] is None
    finally:
        await migrated.close()


@pytest.mark.asyncio
async def test_human_prompt_migration_never_partially_rewrites_a_template(tmp_path: Path) -> None:
    """One invalid Human step keeps every step in that template unchanged."""
    path = tmp_path / "human-prompts.db"
    db = Database(path)
    await db.connect()
    await db.init_schema()
    store = Store(db.connection, db.txn_connection)
    body = {
        "name": "legacy",
        "entry": "first",
        "steps": {
            "first": {
                "type": "human",
                "config": "Review",
                "input_values": ["revise"],
                "input_config": "Explain",
                "outputs": [{"name": "decision", "format": {"type": "enum", "values": ["revise"]}}],
            },
            "second": {
                "type": "human",
                "config": "Review again",
                "input_values": ["yes"],
                "input_config": "Explain",
                "outputs": [
                    {"name": "first", "format": {"type": "enum", "values": ["yes"]}},
                    {"name": "second", "format": {"type": "enum", "values": ["yes"]}},
                ],
            },
        },
    }
    raw = json.dumps(body, ensure_ascii=False)
    await store.insert_template(name="legacy", body_json=raw, created_at="now", updated_at="now")
    try:
        assert await store.migrate_human_input_prompts(updated_at="later") == ["legacy"]
        row = await store.get_template("legacy")
        assert row is not None
        assert row["body_json"] == raw
    finally:
        await db.close()
