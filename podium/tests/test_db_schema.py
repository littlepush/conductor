"""db schema tests (design D7): the turns table thought_level / model columns + the schema_version marker.

Development-stage convention: no migration mechanism — new columns are added directly to the CREATE TABLE statements, and an existing old database is deleted and rebuilt by the user.
"""

from pathlib import Path

import aiosqlite
import pytest

from podium.db import SCHEMA_VERSION, Database, read_schema_version


@pytest.mark.asyncio
async def test_turns_table_has_thought_level_column(tmp_path: Path) -> None:
    """After init_schema on a fresh database, turns has the nullable thought_level column and meta.schema_version matches the constant."""
    db_path = tmp_path / "podium.db"
    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(turns)") as cursor,
        ):
            columns = {row[1] for row in await cursor.fetchall()}
        assert "thought_level" in columns
        assert "model" in columns
        assert "auto_choose_enabled" in columns
        assert "input_source" in columns
        assert "original_requirement_turn_id" in columns
        assert await read_schema_version(db_path) == SCHEMA_VERSION == 31
        assert {"timing_state_json", "timing_json"} <= columns
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(stats_turns_archive)") as cursor,
        ):
            archive_columns = {row[1] for row in await cursor.fetchall()}
        assert {"turn_id", "timing_json", "provider_usage_json"} <= archive_columns
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA index_list(stats_turns_archive)") as cursor,
        ):
            archive_indexes = {row[1] for row in await cursor.fetchall()}
        assert "idx_stats_turns_archive_turn_id" in archive_indexes

        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(template_canvas)") as cursor,
        ):
            canvas_columns = {row[1] for row in await cursor.fetchall()}
        assert canvas_columns == {"name", "canvas_json", "created_at", "updated_at"}
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(custom_skins)") as cursor,
        ):
            skin_columns = {row[1] for row in await cursor.fetchall()}
        assert skin_columns == {"id", "name", "base_skin", "colors", "created_at", "updated_at"}
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(artifacts)") as cursor,
        ):
            artifact_columns = {row[1] for row in await cursor.fetchall()}
        assert {
            "consume",
            "consumed_cohort",
            "consumed_at",
            "source_turn_id",
        } <= artifact_columns
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(jobs)") as cursor,
        ):
            job_columns = {row[1] for row in await cursor.fetchall()}
        assert "inputs_json" in job_columns
        assert "attempt_no" in job_columns
        assert "previous_job_id" in job_columns
        # v29: the output processing failed flag (Issue #282) — the resume
        # judgment reads it instead of trusting the completed status alone
        assert "output_failed" in job_columns
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(templates)") as cursor,
        ):
            assert "version" not in {row[1] for row in await cursor.fetchall()}

        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(sessions)") as cursor,
        ):
            session_columns = {row[1] for row in await cursor.fetchall()}
        assert "title_source" in session_columns

        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("SELECT name FROM sqlite_master WHERE type='table'") as cursor,
        ):
            tables = {row[0] for row in await cursor.fetchall()}
        assert "turn_startup_paths" in tables
        for table in (
            "mcp_servers",
            "agents_md_sections",
            "skills",
            "provision_ledger",
            "sync_runs",
        ):
            assert table in tables, table
        assert "custom_agents" not in tables

        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
                " AND name IN ('stats_turns_archive', 'stats_jobs_archive')"
            ) as cursor,
        ):
            assert {row[0] for row in await cursor.fetchall()} == {
                "stats_turns_archive",
                "stats_jobs_archive",
            }

        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(opened_sessions)") as cursor,
        ):
            opened_columns = {row[1] for row in await cursor.fetchall()}
        assert {"session_id", "opened_at"} <= opened_columns

        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(last_selected)") as cursor,
        ):
            last_selected_columns = {row[1] for row in await cursor.fetchall()}
        assert {"id", "payload_json", "updated_at"} <= last_selected_columns

        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(events)") as cursor,
        ):
            event_columns = {row[1] for row in await cursor.fetchall()}
        assert "step_id" in event_columns
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'tool_calls'"
            ) as cursor,
        ):
            assert await cursor.fetchone() is None
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(messages)") as cursor,
        ):
            message_columns = {row[1] for row in await cursor.fetchall()}
        assert "request_id" in message_columns
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_v26_to_v27_migration_adds_message_request_id(tmp_path: Path) -> None:
    """A v26 database keeps its messages and adds the request identifier column."""
    db_path = tmp_path / "podium.db"
    async with aiosqlite.connect(db_path) as conn:
        await conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '26')")
        await conn.execute(
            "CREATE TABLE messages ("
            " id INTEGER PRIMARY KEY, turn_id TEXT NOT NULL, session_id TEXT NOT NULL,"
            " message_id TEXT NOT NULL, role TEXT NOT NULL, subagent TEXT, origin TEXT NOT NULL,"
            " content_json TEXT NOT NULL, content_text TEXT NOT NULL,"
            " synthetic_message_id INTEGER NOT NULL DEFAULT 0, started_at TEXT NOT NULL,"
            " ended_at TEXT, job_id TEXT)"
        )
        await conn.execute(
            "INSERT INTO messages(id, turn_id, session_id, message_id, role, origin,"
            " content_json, content_text, started_at)"
            " VALUES (1, 'tn_1', 'cs_1', 'm_1', 'user', 'human', '[]', 'kept', 't1')"
        )
        await conn.commit()

    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()
        assert await read_schema_version(db_path) == SCHEMA_VERSION
        async with db.connection.execute("PRAGMA table_info(messages)") as cursor:
            columns = {row[1] for row in await cursor.fetchall()}
        assert "request_id" in columns
        async with db.connection.execute(
            "SELECT content_text, request_id FROM messages WHERE id = 1"
        ) as cursor:
            assert tuple(await cursor.fetchone()) == ("kept", None)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_v11_to_v12_migration_adds_title_source(tmp_path: Path) -> None:
    """Test that v11 to v12 migration adds title source."""
    db_path = tmp_path / "podium.db"

    async with aiosqlite.connect(db_path) as conn:
        await conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '11')")
        await conn.execute(
            "CREATE TABLE sessions (session_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '',"
            " created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        await conn.execute(
            "INSERT INTO sessions(session_id, title, created_at, updated_at)"
            " VALUES ('cs_1', 'old title', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"
        )
        await conn.commit()
    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()
        assert await read_schema_version(db_path) == SCHEMA_VERSION
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute(
                "SELECT title, title_source FROM sessions WHERE session_id = 'cs_1'"
            ) as cursor,
        ):
            row = await cursor.fetchone()
        assert row == ("old title", "derived")
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_v13_to_v14_migration_drops_custom_agents(tmp_path: Path) -> None:
    """Test that v13 to v14 migration drops custom agents."""
    db_path = tmp_path / "podium.db"
    async with aiosqlite.connect(db_path) as conn:
        await conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '13')")
        await conn.execute("CREATE TABLE custom_agents (id TEXT PRIMARY KEY, name TEXT)")
        await conn.execute("INSERT INTO custom_agents(id, name) VALUES ('ag_1', 'archer')")
        await conn.execute(
            "CREATE TABLE provision_ledger (provider TEXT, kind TEXT, name TEXT,"
            " PRIMARY KEY (provider, kind, name))"
        )
        await conn.execute(
            "INSERT INTO provision_ledger(provider, kind, name) VALUES"
            " ('opencode', 'agents', 'archer'), ('opencode', 'skills', 'glab-cli')"
        )
        await conn.commit()
    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()
        assert await read_schema_version(db_path) == SCHEMA_VERSION
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'custom_agents'"
            ) as cursor,
        ):
            assert await cursor.fetchone() is None
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("SELECT provider, kind, name FROM provision_ledger") as cursor,
        ):
            assert await cursor.fetchall() == [("opencode", "skills", "glab-cli")]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_v14_to_v15_migration_adds_last_selected(tmp_path: Path) -> None:
    """Test that v14 to v15 migration adds last selected."""
    db_path = tmp_path / "podium.db"
    async with aiosqlite.connect(db_path) as conn:
        await conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '14')")
        await conn.commit()
    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()
        assert await read_schema_version(db_path) == SCHEMA_VERSION
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(last_selected)") as cursor,
        ):
            columns = {row[1] for row in await cursor.fetchall()}
        assert {"id", "payload_json", "updated_at"} <= columns
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_thought_level_column_is_nullable(tmp_path: Path) -> None:
    """Omitting thought_level on insert leaves the column NULL (NULL = unspecified)."""
    db_path = tmp_path / "podium.db"
    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()
        async with aiosqlite.connect(db_path) as conn:
            await conn.execute(
                "INSERT INTO turns(turn_id, session_id, provider, workdir, prompt_json,"
                " status, created_at) VALUES ('tn_1', 'cs_1', 'opencode', '/tmp', '[]',"
                " 'pending', '2026-10-17T00:00:00+00:00')"
            )
            await conn.commit()
            async with conn.execute(
                "SELECT thought_level FROM turns WHERE turn_id = 'tn_1'"
            ) as cursor:
                row = await cursor.fetchone()
        assert row is not None and row[0] is None
    finally:
        await db.close()
