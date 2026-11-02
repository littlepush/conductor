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
        assert await read_schema_version(db_path) == SCHEMA_VERSION == 8
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(tool_calls)") as cursor,
        ):
            tool_columns = {row[1] for row in await cursor.fetchall()}
        assert "subagent" in tool_columns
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
