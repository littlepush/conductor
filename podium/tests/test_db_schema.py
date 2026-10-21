"""db schema 测试（设计 D7）：turns 表 thought_level 列 + schema_version 标注。

开发阶段约定：无迁移机制——建表语句直接加列，存量旧库由用户删除重建。
"""

from pathlib import Path

import aiosqlite
import pytest

from podium.db import SCHEMA_VERSION, Database, read_schema_version


@pytest.mark.asyncio
async def test_turns_table_has_thought_level_column(tmp_path: Path) -> None:
    """新建库 init_schema 后 turns 含 thought_level 列（nullable），meta.schema_version 与常量一致。"""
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
        assert await read_schema_version(db_path) == SCHEMA_VERSION == 4
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_thought_level_column_is_nullable(tmp_path: Path) -> None:
    """省略 thought_level 插入 → 列为 NULL（NULL = 未指定）。"""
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
