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
        assert await read_schema_version(db_path) == SCHEMA_VERSION == 11
        # v10：统计归档表（删除会话不回收已产生的用量统计）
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
        # v11：已打开会话清单（侧栏清单跟服务端走）
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(opened_sessions)") as cursor,
        ):
            opened_columns = {row[1] for row in await cursor.fetchall()}
        assert {"session_id", "opened_at"} <= opened_columns
        # 事件表带 step 归属（session -> turn -> step -> event_list 嵌套）；
        # tool_calls 表已删（事件是原子记录，聚合投影不再保留）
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
