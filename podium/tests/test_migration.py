"""schema 迁移测试（设计文档 §4.5 / §7 / §10 C0 + C4 schema v3）。

覆盖：v1 旧库升级后（schema v2）再演进到 v3（messages 去重唯一索引纳入 job_id）； turns / bindings 建新表复制数据完整（行数与内容一致、
新列取缺省值）、provider 解除 NOT NULL、bindings 主键含 conversation（存量
行为 main）、4 张新表存在、messages / events 有 job_id 列、迁移幂等
（再启动不变化）、新库直接建出 v2。
"""

from __future__ import annotations

from pathlib import Path

import aiosqlite
import pytest

from podium.db import Database, read_schema_version

# v1 的建表语句（与 schema v1 定版一致；用于先造一个 v1 旧库）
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

NEW_TABLES = ("templates", "jobs", "artifacts", "job_transitions")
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


async def _table_names(conn: aiosqlite.Connection) -> set[str]:
    async with conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ) as cursor:
        return {row[0] for row in await cursor.fetchall()}


async def _columns(conn: aiosqlite.Connection, table: str) -> list[str]:
    async with conn.execute(f"PRAGMA table_info({table})") as cursor:
        return [row[1] for row in await cursor.fetchall()]


async def _make_v1_db(path: Path) -> dict[str, list[tuple]]:
    """造一个带存量数据的 v1 库，返回复制前用于比对的原始行。"""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(_V1_SCHEMA)
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '1')")
        await conn.execute(
            "INSERT INTO sessions VALUES ('cs_a', '会话A', 'fake', '/w', 't1', 't1')"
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
            " VALUES ('tn_1', 'cs_a', 'm1', 'user', 'podium', '[]', '你好', 't1')"
        )
        await conn.execute(
            "INSERT INTO events(event_id, turn_id, session_id, event, ts, payload_json)"
            " VALUES ('e1', 'tn_1', 'cs_a', 'turn.started', 't1', '{}')"
        )
        await conn.commit()
    return {"turns": turn_rows}


@pytest.mark.asyncio
async def test_fresh_db_is_v3(tmp_path: Path) -> None:
    """新库直接建出最新 schema（12 张表 + schema_version=3）。"""
    path = tmp_path / "fresh.db"
    db = Database(path)
    await db.connect()
    await db.init_schema()
    names = await _table_names(db.connection)
    assert set(OLD_TABLES) | set(NEW_TABLES) <= names
    assert await read_schema_version(path) == 3
    await db.close()


@pytest.mark.asyncio
async def test_v1_migration_preserves_data(tmp_path: Path) -> None:
    """v1 升 v2：turns / bindings 行数与内容一致，新列取缺省值，provider 可空。"""
    path = tmp_path / "v1.db"
    original = await _make_v1_db(path)
    db = Database(path)
    await db.connect()
    await db.init_schema()
    conn = db.connection
    assert await read_schema_version(path) == 3
    assert set(NEW_TABLES) <= await _table_names(conn)
    # turns：行数与旧行内容逐列一致；新列取缺省值
    async with conn.execute("SELECT * FROM turns ORDER BY turn_id") as cursor:
        keys = [d[0] for d in cursor.description]
        rows = await cursor.fetchall()
    assert len(rows) == len(original["turns"])
    for row, old in zip(rows, original["turns"], strict=True):
        got = dict(zip(keys, row, strict=True))
        want = dict(zip(keys[:21], old, strict=True))
        for key in keys[:21]:
            assert got[key] == want[key], f"列 {key} 迁移后不一致"
        assert got["mode"] == "single"
        assert got["template_name"] is None
        assert got["template_version"] is None
        assert got["template_json"] is None
        assert got["response_text"] is None
    assert "mode" in keys and "response_text" in keys
    # bindings：存量行 conversation='main'，行数一致
    async with conn.execute(
        "SELECT session_id, provider, agent_session_id, updated_at, conversation"
        " FROM bindings ORDER BY provider"
    ) as cursor:
        binding_rows = await cursor.fetchall()
    assert binding_rows == [
        ("cs_a", "fake", "ag_1", "t1", "main"),
        ("cs_a", "other", "ag_2", "t2", "main"),
    ]
    # 新主键允许同 (session, provider) 不同槽位
    await conn.execute(
        "INSERT INTO bindings VALUES ('cs_a', 'fake', 'ag_slot', 't3', 'step_archer')"
    )
    # provider 列可空（编排 turn 的存储前提）
    await conn.execute(
        "INSERT INTO turns(turn_id, session_id, provider, workdir, prompt_json,"
        " status, created_at) VALUES ('tn_orch', 'cs_a', NULL, '/w', '[]',"
        " 'completed', 't9')"
    )
    # messages / events 有 job_id 列
    assert "job_id" in await _columns(conn, "messages")
    assert "job_id" in await _columns(conn, "events")
    await db.close()


@pytest.mark.asyncio
async def test_v1_migration_idempotent(tmp_path: Path) -> None:
    """迁移幂等：升级后再启动，版本与数据都不变化。"""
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
    # 第二次启动
    db2 = Database(path)
    await db2.connect()
    await db2.init_schema()
    conn = db2.connection
    assert await read_schema_version(path) == 3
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
    """迁移中途失败：事务整体回滚，库保持 v1 原样，下次启动可重新迁移成功。

    用「DROP TABLE turns 时抛错」模拟复制做到一半崩溃——若迁移没有包裹
    事务，此刻 turns 已被删除、RENAME 未执行，库就损坏了。
    """
    path = tmp_path / "v1.db"
    await _make_v1_db(path)
    db = Database(path)
    await db.connect()
    conn = db.connection
    original_execute = type(conn).execute

    def fail_on_drop(self, sql, *args, **kwargs):  # type: ignore[no-untyped-def]
        if sql.startswith("DROP TABLE turns"):
            raise RuntimeError("模拟迁移中途失败")
        return original_execute(self, sql, *args, **kwargs)

    monkeypatch.setattr(type(conn), "execute", fail_on_drop)
    with pytest.raises(RuntimeError, match="模拟迁移中途失败"):
        await db.init_schema()
    monkeypatch.undo()
    # 库未被破坏：turns 表还在、数据完整、版本号仍是 1
    async with conn.execute("SELECT COUNT(*) FROM turns") as cursor:
        assert (await cursor.fetchone())[0] == 2
    async with conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'bindings_v2'"
    ) as cursor:
        assert await cursor.fetchone() is None  # 半成品表被回滚
    assert await read_schema_version(path) == 1
    await db.close()
    # 下次启动：重新迁移成功，数据完整升到 v2
    db2 = Database(path)
    await db2.connect()
    await db2.init_schema()
    assert await read_schema_version(path) == 3
    async with db2.connection.execute("SELECT COUNT(*) FROM turns") as cursor:
        assert (await cursor.fetchone())[0] == 2
    await db2.close()


@pytest.mark.asyncio
async def test_messages_dedup_index_includes_job_id(tmp_path: Path) -> None:
    """schema v3 回归（C4 e2e 发现）：去重唯一索引含 job_id。

    - 不同 job 的相同 (turn_id, message_id, role, subagent) 共存（编排 turn
      内各 agent 会话独立生成 message_id，按 job 归因互不覆盖）；
    - 同 job 内重复 message_id 仍拦截（IntegrityError）；
    - job_id 为 NULL 的旧行为不变：同键重复仍拦截。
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

    # 不同 job：相同 message_id 共存
    await insert("m_1", "jb_a")
    await insert("m_1", "jb_b")
    # 同 job：重复拦截
    with pytest.raises(aiosqlite.IntegrityError):
        await insert("m_1", "jb_a")
    # job_id 为 NULL：重复仍拦截（旧行为不变）
    await insert("m_null", None)
    with pytest.raises(aiosqlite.IntegrityError):
        await insert("m_null", None)
    # 索引定义含 job_id 归一
    async with conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = 'idx_messages_dedup'"
    ) as cursor:
        sql = (await cursor.fetchone())[0]
    assert "ifnull(job_id" in sql
    await db.close()


@pytest.mark.asyncio
async def test_v1_upgrade_rebuilds_dedup_index_with_job_id(tmp_path: Path) -> None:
    """v1 升级后 idx_messages_dedup 重建为含 ifnull(job_id 的新形态（建议 3）。"""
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
