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
        assert await read_schema_version(db_path) == SCHEMA_VERSION == 30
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
        # v17：产物消费标记列 + job 输入快照列（模板数据流升级）；模板版本号列删除
        # （Issue #82，templates 表重建为无 version 形态）；v18：template_canvas
        # 画布形态表新增（与模板规则体分开存储）；v19：custom_skins 自定义皮肤
        # 表新增（api.md §4.8，外观页皮肤库跟服务端走）；v22：agent 步骤多 provider
        # 候选的尝试记录两列（attempt_no / previous_job_id）；v23：jobs.step_type
        # 步骤类型列 + job_execution_records 执行记录表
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
        # v12：会话标题来源标记（'derived' 派生 / 'user' 手动改名 / 'provider'
        # agent 侧标题更新——provider 标题不覆盖用户手改的守卫位）
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(sessions)") as cursor,
        ):
            session_columns = {row[1] for row in await cursor.fetchall()}
        assert "title_source" in session_columns
        # v13：扩展配置统一管理新表存在（v14 删 custom_agents 后剩五张，
        # 且 custom_agents 不得再出现）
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
        # v15：新建会话的上次选择记忆（单行表：id 恒为 1）
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA table_info(last_selected)") as cursor,
        ):
            last_selected_columns = {row[1] for row in await cursor.fetchall()}
        assert {"id", "payload_json", "updated_at"} <= last_selected_columns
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
            assert await cursor.fetchone() == ("kept", None)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_v11_to_v12_migration_adds_title_source(tmp_path: Path) -> None:
    """存量 v11 库启动补列：sessions.title_source 带 'derived' 默认值，存量行标题不动。"""
    db_path = tmp_path / "podium.db"
    # 手工搭一个 v11 形态的最小库（sessions 无 title_source 列，meta 记 11）
    async with aiosqlite.connect(db_path) as conn:
        await conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '11')")
        await conn.execute(
            "CREATE TABLE sessions (session_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '',"
            " created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        await conn.execute(
            "INSERT INTO sessions(session_id, title, created_at, updated_at)"
            " VALUES ('cs_1', '旧标题', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"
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
        assert row == ("旧标题", "derived")
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_v13_to_v14_migration_drops_custom_agents(tmp_path: Path) -> None:
    """存量 v13 库启动迁移：custom_agents 表删除，provision_ledger 里 kind='agents'
    的记账行清掉，其他 kind 的行不动（Issue #65 自定义 agent 功能移除）。"""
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
    """存量 v14 库启动迁移：补出 last_selected 表（纯新表，不动存量数据）。"""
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
