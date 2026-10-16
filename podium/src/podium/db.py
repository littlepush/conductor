"""SQLite 存储底座（设计文档 D4 / §7.1）。

aiosqlite 单连接 + WAL；schema 一次建齐（全部 IF NOT EXISTS，重复启动无害），
meta 表记录 schema_version。本模块只管连接与建表；业务表读写属于
store 仓储层（唯一碰 SQL 的模块）。

用法示例：
    db = Database(config.db_path)
    await db.connect()
    await db.init_schema()
    ...
    await db.close()
"""

from __future__ import annotations

from pathlib import Path

import aiosqlite

SCHEMA_VERSION = 2

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id       TEXT PRIMARY KEY,
    title            TEXT NOT NULL DEFAULT '',
    default_provider TEXT,
    default_workdir  TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bindings (
    session_id       TEXT NOT NULL,
    provider         TEXT NOT NULL,
    agent_session_id TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    PRIMARY KEY (session_id, provider)
);

CREATE TABLE IF NOT EXISTS turns (
    turn_id           TEXT PRIMARY KEY,
    session_id        TEXT NOT NULL,
    provider          TEXT NOT NULL,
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
    open_tool_calls_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id, created_at);

CREATE TABLE IF NOT EXISTS messages (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id              TEXT NOT NULL,
    session_id           TEXT NOT NULL,
    message_id           TEXT NOT NULL,
    role                 TEXT NOT NULL,
    subagent             TEXT,
    origin               TEXT NOT NULL,
    content_json         TEXT NOT NULL,
    content_text         TEXT NOT NULL,
    synthetic_message_id INTEGER NOT NULL DEFAULT 0,
    started_at           TEXT NOT NULL,
    ended_at             TEXT
);
-- 唯一索引必须含 role：协议闭合判定允许「role 变化而 message_id 不变」的合法流，
-- 与聚合键 (session_id, message_id, subagent) + role 严格一致。
CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_dedup
    ON messages(turn_id, message_id, role, ifnull(subagent, ''));
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);

CREATE TABLE IF NOT EXISTS tool_calls (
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

CREATE TABLE IF NOT EXISTS events (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id     TEXT NOT NULL UNIQUE,
    turn_id      TEXT NOT NULL,
    session_id   TEXT NOT NULL,
    event        TEXT NOT NULL,
    ts           TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_turn ON events(turn_id, seq);

CREATE TABLE IF NOT EXISTS metadata_snapshots (
    cache_key    TEXT PRIMARY KEY,
    provider     TEXT NOT NULL,
    workdir      TEXT,
    payload_json TEXT NOT NULL,
    collected_at TEXT NOT NULL
);
"""


class Database:
    """aiosqlite 连接的薄封装：connect → init_schema → 使用 → close。"""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._conn: aiosqlite.Connection | None = None

    @property
    def connection(self) -> aiosqlite.Connection:
        """底层连接（业务仓储层用；未连接时抛 RuntimeError）。"""
        if self._conn is None:
            raise RuntimeError("数据库尚未连接（先调用 connect()）")
        return self._conn

    async def connect(self) -> None:
        """打开连接并启用 WAL（单进程本地服务，WAL 兼顾读写并发）。"""
        self._conn = await aiosqlite.connect(self._path)
        await self._conn.execute("PRAGMA journal_mode = WAL")

    async def init_schema(self) -> None:
        """建齐全部表与索引，并记录 schema_version（已存在则不动）。"""
        conn = self.connection
        await conn.executescript(_SCHEMA_SQL)
        await conn.execute(
            "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        await conn.commit()

    async def close(self) -> None:
        """关闭连接（幂等）。"""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None


async def read_schema_version(path: Path) -> int | None:
    """读取库文件里的 schema_version（未记录返回 None；排障与测试用）。"""
    async with (
        aiosqlite.connect(path) as conn,
        conn.execute("SELECT value FROM meta WHERE key = 'schema_version'") as cursor,
    ):
        row = await cursor.fetchone()
    if row is None:
        return None
    return int(row[0])
