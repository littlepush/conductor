"""SQLite 存储底座（设计文档 D4 / §7.1）。

aiosqlite 单连接 + WAL；schema_version 记录在 meta 表。新库一次建齐完整
的 v4 形态（全部 IF NOT EXISTS，重复启动无害）；v1 旧库启动时做一次
v1→v2 迁移：新增 4 张编排表（templates / jobs / artifacts /
job_transitions），turns 与 bindings 因约束变更走「建新表复制」
（provider 解除 NOT NULL、bindings 主键扩展 conversation 槽位，存量数据
完整保留），messages / events 直接加列。迁移整体包在一个事务里执行，
中途失败整体回滚、不损坏库；版本号守卫保证只跑一次，可重复启动。

v2 旧库启动时补建 messages 去重唯一索引（v2→v3）；v3 旧库启动时补三列
可空字段（v3→v4）：jobs.wait_kind、jobs.waiting_request_json、
turns.resumed_from。三列都可空，旧行 NULL 即缺省值，无破坏性迁移。
v4 旧库启动时补建 job_activations 表（v4→v5，编排汇聚的激活登记）：纯新表、
不碰存量数据，建表语句在上面的完整 schema 里（IF NOT EXISTS，重复执行无害）。
v5 旧库启动时补建 queued_tasks 表（v5→v6，会话内任务排队队列）：同样是纯新表，
不碰存量数据，建表语句在上面的完整 schema 里（IF NOT EXISTS，重复执行无害）。

本模块只管连接、建表与迁移；业务表读写属于 store 仓储层（唯一碰 SQL 的模块）。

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

SCHEMA_VERSION = 6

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
    conversation     TEXT NOT NULL DEFAULT 'main',
    PRIMARY KEY (session_id, provider, conversation)
);

CREATE TABLE IF NOT EXISTS turns (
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
    response_text     TEXT,
    -- schema v4：接续链上指向的上一环 turn 标识（NULL = 不是接续出来的 turn）
    resumed_from      TEXT
);
CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id, created_at);

CREATE TABLE IF NOT EXISTS templates (
    name        TEXT PRIMARY KEY,
    version     INTEGER NOT NULL,
    body_json   TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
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
    -- prompt_json 格式按 kind 区分（W3 起；T11 消费 prompt_history 前必读）：
    -- kind='step'（含简单 turn 的隐式 _main）= 下发块列表的 JSON 文本
    -- （加工后的初始块列表：四段文本块 + 可选附件附加段，job 行 = 下发全文）；
    -- kind='formatter' 与人工确认节点（waiting_human）= 提示词纯文本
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
    finished_at         TEXT,
    -- schema v4：等待类型（declared = 模板声明的人工步骤等待；
    -- agent_question = agent 提问触发的等待；NULL = 不在等待中）
    wait_kind           TEXT,
    -- schema v4：等待中的人工请求原文（kind / title / description /
    -- options 的 JSON 文本；等待时写入、解决时清空）
    waiting_request_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_turn ON jobs(turn_id, seq);

CREATE TABLE IF NOT EXISTS artifacts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id     TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    name        TEXT NOT NULL,
    job_id      TEXT NOT NULL,
    formatted   INTEGER NOT NULL DEFAULT 0,
    format_json TEXT,
    update_mode TEXT NOT NULL DEFAULT 'overwrite',
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    UNIQUE (turn_id, name)
);

CREATE TABLE IF NOT EXISTS job_transitions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id      TEXT NOT NULL,
    from_job_id  TEXT NOT NULL,
    step_id      TEXT NOT NULL,
    matched      INTEGER,
    detail_json  TEXT NOT NULL,
    next_step_id TEXT,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_activations (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id        TEXT NOT NULL,
    seq            INTEGER NOT NULL,
    wave_seq       INTEGER NOT NULL,
    source_job_id  TEXT NOT NULL,
    target_step_id TEXT NOT NULL,
    -- state 枚举：pending（已登记未进入）→ entered（已进入执行）；
    -- voided（作废，分流阶段 T2 起使用，建表即定义）
    state          TEXT NOT NULL,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_job_activations_turn ON job_activations(turn_id, seq);

CREATE TABLE IF NOT EXISTS queued_tasks (
    queue_id        TEXT PRIMARY KEY,   -- qu_ + 小写 ULID
    session_id      TEXT NOT NULL,
    provider        TEXT,               -- 已解析（发布参数或缺省回退后的值）
    agent           TEXT,
    thought_level   TEXT,
    workdir         TEXT NOT NULL,      -- 已解析并校验存在的目录
    prompt_json     TEXT NOT NULL,      -- 用户原始输入的 prompt 块（内容不加工）
    -- 编排模板快照（入队时冻结；简单任务三列全 NULL）
    template_name     TEXT,
    template_version  INTEGER,
    template_json     TEXT,
    created_at      TEXT NOT NULL       -- FIFO 排序键
);
CREATE INDEX IF NOT EXISTS idx_queued_tasks_session ON queued_tasks(session_id, created_at);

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
    ended_at             TEXT,
    job_id               TEXT
);
-- 唯一索引必须含 role：协议闭合判定允许「role 变化而 message_id 不变」的合法流，
-- 与聚合键 (session_id, message_id, subagent) + role 严格一致。
-- job_id 纳入唯一索引（schema v3，C4 e2e 发现）：编排 turn 内不同 job 的
-- message_id 可能相同（各 agent 会话独立生成），按 job 归因共存互不覆盖。
CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_dedup
    ON messages(turn_id, message_id, role, ifnull(subagent, ''), ifnull(job_id, ''));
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
    payload_json TEXT NOT NULL,
    job_id       TEXT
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

# v1 → v2 迁移：4 张新表 + turns / bindings 建新表复制（messages / events 的
# job_id 列由 init_schema 的 pragma 补列完成）。复制语句按列名显式映射，存量行
# 完整保留（provider 原值照搬；turns 新列取缺省值 single / NULL，bindings
# 存量行 conversation 统一为 'main'）。只在 meta.schema_version == 1 时执行。
_MIGRATE_V1_TO_V2_SQL = """
CREATE TABLE IF NOT EXISTS templates (
    name        TEXT PRIMARY KEY,
    version     INTEGER NOT NULL,
    body_json   TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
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
CREATE INDEX IF NOT EXISTS idx_jobs_turn ON jobs(turn_id, seq);

CREATE TABLE IF NOT EXISTS artifacts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id     TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    name        TEXT NOT NULL,
    job_id      TEXT NOT NULL,
    formatted   INTEGER NOT NULL DEFAULT 0,
    format_json TEXT,
    update_mode TEXT NOT NULL DEFAULT 'overwrite',
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    UNIQUE (turn_id, name)
);

CREATE TABLE IF NOT EXISTS job_transitions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id      TEXT NOT NULL,
    from_job_id  TEXT NOT NULL,
    step_id      TEXT NOT NULL,
    matched      INTEGER,
    detail_json  TEXT NOT NULL,
    next_step_id TEXT,
    created_at   TEXT NOT NULL
);

CREATE TABLE turns_v2 (
    turn_id           TEXT PRIMARY KEY,
    session_id        TEXT NOT NULL,
    provider          TEXT,
    agent             TEXT,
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
INSERT INTO turns_v2(
    turn_id, session_id, provider, agent, workdir, prompt_json, status,
    stop_reason, exit_code, baton_instance, baton_version, agent_session_id,
    error_code, error_message, created_at, started_at, finished_at,
    duration_ms, usage_json, prompt_summary, open_tool_calls_json
)
SELECT
    turn_id, session_id, provider, agent, workdir, prompt_json, status,
    stop_reason, exit_code, baton_instance, baton_version, agent_session_id,
    error_code, error_message, created_at, started_at, finished_at,
    duration_ms, usage_json, prompt_summary, open_tool_calls_json
FROM turns;
DROP TABLE turns;
ALTER TABLE turns_v2 RENAME TO turns;
CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id, created_at);

CREATE TABLE bindings_v2 (
    session_id       TEXT NOT NULL,
    provider         TEXT NOT NULL,
    agent_session_id TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    conversation     TEXT NOT NULL DEFAULT 'main',
    PRIMARY KEY (session_id, provider, conversation)
);
INSERT INTO bindings_v2(session_id, provider, agent_session_id, updated_at, conversation)
SELECT session_id, provider, agent_session_id, updated_at, 'main' FROM bindings;
DROP TABLE bindings;
ALTER TABLE bindings_v2 RENAME TO bindings;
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
        """打开连接并启用 WAL（单进程本地服务，WAL 兼顾读写并发）。

        isolation_level=None（自动提交模式）：每条语句即时落库；显式事务
        （record_transition_with_activations 的审计 + 激活同事务）经
        BEGIN IMMEDIATE … COMMIT 自行控制。T3 并行分支会交错执行仓储
        调用——隐式事务下别处的 commit() 会把在途显式事务一并提交，自动
        提交模式消除这一交错。
        """
        self._conn = await aiosqlite.connect(self._path, isolation_level=None)
        await self._conn.execute("PRAGMA journal_mode = WAL")

    async def init_schema(self) -> None:
        """建齐全部表与索引；v1 / v2 / v3 旧库做对应迁移（版本号守卫，只跑一次）。"""
        conn = self.connection
        version = await self._read_version()
        if version == 1:
            # 只有 v1 旧库才走迁移（新库的 turns / bindings 由下面的完整
            # schema 直接建出 v2 形态，不需要也不允许跑复制语句）
            await self._run_migration()
            # job_id 归因列先补齐（v1 迁移路径），再建 messages 上的去重唯一
            # 索引（索引定义含 job_id，列必须先存在）
            for table in ("messages", "events"):
                await self._add_column_if_missing(table, "job_id", "TEXT")
        await conn.executescript(_SCHEMA_SQL)
        if version is not None and version < 3:
            # v2 → v3：messages 去重唯一索引纳入 job_id（C4 e2e 发现：编排
            # turn 内不同 job 的 message_id 可能相同，按 job 归因共存）
            await conn.execute("DROP INDEX IF EXISTS idx_messages_dedup")
            await conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_dedup"
                " ON messages(turn_id, message_id, role, ifnull(subagent, ''),"
                " ifnull(job_id, ''))"
            )
        if version is not None and version < 4:
            # v3 → v4：加三列可空字段（agent 人工请求与异常收尾接续共用）：
            # jobs.wait_kind（等待类型）、jobs.waiting_request_json（等待中的
            # 人工请求原文）、turns.resumed_from（接续链上的上一环 turn）。
            # 三列都可空，旧行 NULL 即缺省值，不改存量数据。
            # 逐列加、每列都先查存在与否：中途失败留下的半成品列下次启动
            # 会被跳过（幂等），版本号没写回就还会重跑一遍，不会重复加列。
            await self._add_column_if_missing("jobs", "wait_kind", "TEXT")
            await self._add_column_if_missing("jobs", "waiting_request_json", "TEXT")
            await self._add_column_if_missing("turns", "resumed_from", "TEXT")
        if version is not None and version < 5:
            # v4 → v5：新增 job_activations 表（激活登记，编排汇聚 T1）。
            # 纯新表、不碰存量数据：建表语句在上面的完整 schema 里
            # （IF NOT EXISTS，重复执行无害），这里无需额外迁移语句，
            # 版本号在函数末尾统一写回。
            pass
        if version is not None and version < 6:
            # v5 → v6：新增 queued_tasks 表（会话内任务排队队列，设计 §4.2）。
            # 纯新表、不碰存量数据：建表语句在上面的完整 schema 里
            # （IF NOT EXISTS，重复执行无害），这里无需额外迁移语句，
            # 版本号在函数末尾统一写回。
            pass
        await conn.execute(
            "INSERT INTO meta(key, value) VALUES ('schema_version', ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(SCHEMA_VERSION),),
        )
        await conn.commit()

    async def _run_migration(self) -> None:
        """执行 v1→v2 迁移：逐语句跑在一个事务里（BEGIN IMMEDIATE … COMMIT）。

        不能用 executescript：它会在执行前隐式提交并逐句自动提交，复制做到
        一半（如 DROP TABLE 之后、RENAME 之前）崩溃会留下损坏的库，且版本号
        守卫会让下次启动无法重跑。整体事务保证中途失败全部回滚、库保持 v1
        原样、下次启动可重新迁移。
        """
        conn = self.connection
        statements = [
            statement.strip() for statement in _MIGRATE_V1_TO_V2_SQL.split(";") if statement.strip()
        ]
        await conn.execute("BEGIN IMMEDIATE")
        try:
            for statement in statements:
                await conn.execute(statement)
        except BaseException:
            await conn.execute("ROLLBACK")
            raise
        await conn.execute("COMMIT")

    async def _read_version(self) -> int | None:
        """读取 meta 表里的 schema_version（表不存在或未记录返回 None）。"""
        conn = self.connection
        async with conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'meta'"
        ) as cursor:
            if await cursor.fetchone() is None:
                return None
        async with conn.execute("SELECT value FROM meta WHERE key = 'schema_version'") as cursor:
            row = await cursor.fetchone()
        return int(row[0]) if row is not None else None

    async def _add_column_if_missing(self, table: str, column: str, decl: str) -> None:
        """表缺该列时用 ALTER TABLE 补上（幂等；v1 迁移路径与 v3→v4 加列使用）。"""
        conn = self.connection
        async with conn.execute(f"PRAGMA table_info({table})") as cursor:
            columns = {row[1] for row in await cursor.fetchall()}
        if column not in columns:
            await conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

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
