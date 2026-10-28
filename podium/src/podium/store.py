"""仓储层：七张表的读写（唯一碰 SQL 的模块，设计文档 §5.2）。

覆盖内部通道与客户端 API 所需的全部读写：会话（含分页列表）、turn
（行读写、分页）、消息（user prompt 落库 + 历史）、工具调用、事件
（去重落库 + 翻页）、binding、启动恢复批量置态、会话级联硬删。

用法示例：
    store = Store(db.connection)
    await store.insert_turn(turn_id=..., session_id=..., provider=..., ...)
    ok = await store.insert_event(event_id=..., ...)  # False = 重复（去重）
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from datetime import datetime
from typing import Any

import aiosqlite

from podium.conductor.human_request import WAIT_KIND_AGENT_QUESTION, WAIT_KIND_DECLARED
from podium.textutil import text_content

# turn 的非终态集合（启动恢复 D14 的扫描范围）
NONTERMINAL_STATUSES = ("pending", "running")

# turn 表允许更新的列白名单（update_turn 的强约束，杜绝动态拼列引入未知列）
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

# job 表允许更新的列白名单（update_job 的强约束，同 update_turn）
JOB_UPDATABLE_COLUMNS = frozenset(
    {
        "status",
        "stop_reason",
        "exit_code",
        "output_json",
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
    }
)


def _parse_iso_ts(value: str) -> datetime:
    """解析 ISO 8601 时间戳（含 Z 后缀）为 aware datetime（TTL 判定用）。"""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _row_to_dict(row: aiosqlite.Row, cursor: aiosqlite.Cursor) -> dict[str, Any]:
    return {
        description[0]: value for description, value in zip(cursor.description, row, strict=False)
    }


class Store:
    """SQL 读写集合：持有一个 aiosqlite 连接，全部方法为薄 SQL 封装。"""

    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn
        # 显式事务的串行化锁（T3：并行分支同时完成评估时 BEGIN 不嵌套）
        self._txn_lock = asyncio.Lock()
        # 显式事务在途标记：事务内的其它 commit 一律跳过（防止并行分支的
        # 普通写入把审计 + 激活的成组事务提前提交）
        self._in_explicit_txn = False

    async def _commit(self) -> None:
        """提交（显式事务在途时跳过——由事务自身的 COMMIT 收口）。"""
        if self._in_explicit_txn:
            return
        await self._conn.commit()

    # ---- 会话 ----

    async def session_exists(self, session_id: str) -> bool:
        """会话是否存在（attach 校验用）。"""
        async with self._conn.execute(
            "SELECT 1 FROM sessions WHERE session_id = ?", (session_id,)
        ) as cursor:
            return await cursor.fetchone() is not None

    async def insert_session(
        self,
        *,
        session_id: str,
        title: str = "",
        default_provider: str | None = None,
        default_workdir: str | None = None,
        created_at: str,
    ) -> None:
        """插入会话行（测试与 S2 创建接口用）。"""
        await self._conn.execute(
            "INSERT INTO sessions(session_id, title, default_provider, default_workdir,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, title, default_provider, default_workdir, created_at, created_at),
        )
        await self._commit()

    async def get_session(self, session_id: str) -> dict[str, Any] | None:
        """按 id 取会话行（无则 None；详情接口与缺省值回退用）。"""
        async with self._conn.execute(
            "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return _row_to_dict(row, cursor) if row is not None else None

    async def rename_session(self, session_id: str, title: str) -> bool:
        """改会话标题（只动 title，不刷新 updated_at）。

        updated_at 的约定是「最近任务活动时间」，只有 turn 发布与 turn 终态
        两个刷新点；重命名是元数据修改，不算任务活动。返回是否有该行
        （False = 会话不存在，供上层判 404）。
        """
        cursor = await self._conn.execute(
            "UPDATE sessions SET title = ? WHERE session_id = ?", (title, session_id)
        )
        await self._commit()
        return cursor.rowcount > 0

    async def touch_session_activity(self, session_id: str, ts: str) -> None:
        """刷新会话的 updated_at（统一口径：最近任务活动时间）。

        只有两个调用时机：turn 发布（pending 建立）与 turn 终态写入。
        重命名等元数据修改不调用（不刷新）。
        """
        await self._conn.execute(
            "UPDATE sessions SET updated_at = ? WHERE session_id = ?", (ts, session_id)
        )
        await self._commit()

    async def list_sessions(
        self, limit: int, offset: int
    ) -> tuple[list[tuple[dict[str, Any], dict[str, Any] | None]], int]:
        """会话列表（按插入倒序），返回 (当前页 [(会话行, 在途 turn 行或 None)], 总数)。

        每会话左连接至多一条在途 turn（status IN pending/running）：D13 发布
        互斥锁保证每会话至多一条在途，关联子查询按 created_at 取最新一条
        作防御（不变量被破坏时也不会让会话在列表里重复出现、破坏分页）。
        """
        async with self._conn.execute("SELECT COUNT(*) FROM sessions") as cursor:
            total = (await cursor.fetchone())[0]
        async with self._conn.execute(
            "SELECT s.*, ("
            " SELECT t.turn_id FROM turns t"
            " WHERE t.session_id = s.session_id AND t.status IN (?, ?)"
            " ORDER BY t.created_at DESC, t.rowid DESC LIMIT 1"
            ") AS _active_turn_id"
            " FROM sessions s"
            " ORDER BY s.rowid DESC LIMIT ? OFFSET ?",
            (*NONTERMINAL_STATUSES, limit, offset),
        ) as cursor:
            fetched = await cursor.fetchall()
        sessions: list[dict[str, Any]] = []
        active_turn_ids: list[str | None] = []
        for row in fetched:
            item = _row_to_dict(row, cursor)
            active_turn_ids.append(item.pop("_active_turn_id"))
            sessions.append(item)
        # 批量取在途 turn 行（每会话至多一条；IN 查询一次拿全当前页）
        actives: dict[str, dict[str, Any]] = {}
        wanted = [turn_id for turn_id in active_turn_ids if turn_id is not None]
        if wanted:
            marks = ", ".join("?" * len(wanted))
            async with self._conn.execute(
                f"SELECT * FROM turns WHERE turn_id IN ({marks})", wanted
            ) as cursor:
                for row in await cursor.fetchall():
                    turn_row = _row_to_dict(row, cursor)
                    actives[turn_row["turn_id"]] = turn_row
        pairs = [
            (session, actives.get(turn_id))
            for session, turn_id in zip(sessions, active_turn_ids, strict=True)
        ]
        return pairs, total

    async def delete_session_cascade(self, session_id: str) -> int:
        """级联硬删会话（turn / 消息 / 工具调用 / 事件 / binding / 排队任务一并清）。

        调用方必须已持有该 session 的发布锁（D13）并确认无在途 turn。
        返回删除的 turn 行数（0 = 会话不存在，供上层判 404）。
        """
        cursor = await self._conn.execute(
            "SELECT COUNT(*) FROM turns WHERE session_id = ?", (session_id,)
        )
        turn_count = (await cursor.fetchone())[0]
        for table in ("messages", "tool_calls", "events", "jobs", "artifacts", "queued_tasks"):
            await self._conn.execute(f"DELETE FROM {table} WHERE session_id = ?", (session_id,))
        # job_transitions 没有 session_id 列（§7），按本会话的 turn 行级联清
        # （必须在删 turns 之前做子查询；NOT IN 一并清掉孤儿行）
        await self._conn.execute(
            "DELETE FROM job_transitions WHERE turn_id IN"
            " (SELECT turn_id FROM turns WHERE session_id = ?)"
            " OR turn_id NOT IN (SELECT turn_id FROM turns)",
            (session_id,),
        )
        for table in ("turns", "bindings", "sessions"):
            await self._conn.execute(f"DELETE FROM {table} WHERE session_id = ?", (session_id,))
        await self._commit()
        return turn_count

    # ---- 排队任务（queued_tasks；会话忙时的待发布请求，设计 §4.2） ----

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
        template_name: str | None = None,
        template_version: int | None = None,
        template_json: str | None = None,
    ) -> None:
        """插入排队任务行（出队前不是 turn、不产生消息）。

        prompt_blocks 存用户原始输入的 prompt 块（内容不加工）；模板三列
        为入队时冻结的快照（简单任务全 NULL）。一个会话可同时持有任意多个
        排队行（主键是 queue_id，session_id 不设唯一约束）。
        """
        await self._conn.execute(
            "INSERT INTO queued_tasks(queue_id, session_id, provider, agent, thought_level,"
            " workdir, prompt_json, template_name, template_version, template_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                queue_id,
                session_id,
                provider,
                agent,
                thought_level,
                workdir,
                json.dumps(prompt_blocks, ensure_ascii=False),
                template_name,
                template_version,
                template_json,
                created_at,
            ),
        )
        await self._commit()

    async def get_queued_task(self, queue_id: str) -> dict[str, Any] | None:
        """按 id 取排队任务行（无则 None）。"""
        async with self._conn.execute(
            "SELECT * FROM queued_tasks WHERE queue_id = ?", (queue_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return _row_to_dict(row, cursor) if row is not None else None

    async def list_queued_tasks(self, session_id: str) -> list[dict[str, Any]]:
        """会话的排队任务全量列表（FIFO：队首在前；ORDER BY created_at, rowid）。

        rowid 作为同一毫秒内多条入队的稳定排序依据（设计 §4.2）。
        """
        async with self._conn.execute(
            "SELECT * FROM queued_tasks WHERE session_id = ? ORDER BY created_at ASC, rowid ASC",
            (session_id,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows]

    async def count_queued_tasks(self, session_id: str) -> int:
        """会话的排队任务数量（队列非空判定与 queued_count 字段用）。"""
        async with self._conn.execute(
            "SELECT COUNT(*) FROM queued_tasks WHERE session_id = ?", (session_id,)
        ) as cursor:
            return (await cursor.fetchone())[0]

    async def get_head_queued_task(self, session_id: str) -> dict[str, Any] | None:
        """会话排队队列的队首（出队候选；队列空返回 None）。"""
        async with self._conn.execute(
            "SELECT * FROM queued_tasks WHERE session_id = ?"
            " ORDER BY created_at ASC, rowid ASC LIMIT 1",
            (session_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return _row_to_dict(row, cursor) if row is not None else None

    async def delete_queued_task(self, queue_id: str) -> bool:
        """删除排队任务行（出队与撤销都是删行；行不存在返回 False）。"""
        cursor = await self._conn.execute(
            "DELETE FROM queued_tasks WHERE queue_id = ?", (queue_id,)
        )
        await self._commit()
        return bool(cursor.rowcount)

    # ---- turn ----

    async def list_queued_task_sessions(self) -> list[str]:
        """有排队任务的会话清单（去重；启动排空的扫描范围，§4.4-3）。"""
        async with self._conn.execute("SELECT DISTINCT session_id FROM queued_tasks") as cursor:
            return [row[0] for row in await cursor.fetchall()]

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
    ) -> None:
        """出队失败的显式收尾（设计 §4.7）：不经发布路径直接构造 failed turn。

        正常发布路径失败时只会抛异常、不会自动产生 failed turn；排队任务
        出队后发布失败（如 workdir 在排队期间被删）由排空逻辑调本方法收尾：
        写 failed turn 行（error_code=dequeue_failed）+ 物化 user prompt 消息
        （不归因到任何 job——没有 job 行），让失败可见于会话历史而不是无声
        消失。turn 帧广播由调用方完成。三步写（turn 行 + 消息行）包在一个
        事务里，与 store 其余复合写一致：要么都在、要么都不在。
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
                await conn.execute(
                    "INSERT INTO turns(turn_id, session_id, provider, agent, thought_level,"
                    " workdir, prompt_json, status, error_code, error_message, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        turn_id,
                        session_id,
                        provider,
                        agent,
                        thought_level,
                        workdir,
                        json.dumps(prompt_blocks, ensure_ascii=False),
                        "failed",
                        error_code,
                        error_message,
                        created_at,
                    ),
                )
                # 终态 turn 直接建立：按「最近任务活动时间」口径同步刷新会话
                # （显式事务在途时 _commit 跳过，由事务 COMMIT 完成提交）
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
                # 无活动事务时回滚会再抛——吞掉，不掩盖原始异常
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
        mode: str = "single",
        template_name: str | None = None,
        template_version: int | None = None,
        template_json: str | None = None,
        resumed_from: str | None = None,
    ) -> None:
        """插入 turn 行（pending 起步；prompt 块列表原文存 JSON）。

        provider 为 None 表示编排 turn（mode='orchestrated'，§4.5：不使用
        保留字标记值，模式语义由 mode 列承载）；template_* 为发布时的模板
        快照（复现依据）；resumed_from 是接续链上的上一环 turn 标识
        （NULL = 不是接续出来的 turn）。
        """
        await self._conn.execute(
            "INSERT INTO turns(turn_id, session_id, provider, agent, thought_level, workdir,"
            " prompt_json, status, created_at, mode, template_name, template_version,"
            " template_json, resumed_from) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                turn_id,
                session_id,
                provider,
                agent,
                thought_level,
                workdir,
                json.dumps(prompt_blocks, ensure_ascii=False),
                status,
                created_at,
                mode,
                template_name,
                template_version,
                template_json,
                resumed_from,
            ),
        )
        await self._commit()

    async def get_turn(self, turn_id: str) -> dict[str, Any] | None:
        """按 id 取 turn 行（无则 None）。"""
        async with self._conn.execute(
            "SELECT * FROM turns WHERE turn_id = ?", (turn_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return _row_to_dict(row, cursor) if row is not None else None

    async def get_active_turn(self, session_id: str) -> dict[str, Any] | None:
        """会话的在途 turn（pending/running，取最新一条；无则 None）。"""
        async with self._conn.execute(
            "SELECT * FROM turns WHERE session_id = ? AND status IN (?, ?)"
            " ORDER BY created_at DESC LIMIT 1",
            (session_id, *NONTERMINAL_STATUSES),
        ) as cursor:
            row = await cursor.fetchone()
        return _row_to_dict(row, cursor) if row is not None else None

    async def list_turns(
        self,
        session_id: str,
        limit: int,
        offset: int,
        *,
        provider: str | None = None,
        mode: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """会话的 turn 列表（按插入倒序，§8.3），返回 (当前页行, 总数)。

        过滤语义（C6 §4.11.4 收敛）：?provider= 对全部 turn 生效（编排
        turn 的 provider 统一记 entry 步骤 provider）；?mode= 按模式过滤
        （single / orchestrated；字段已废弃标注，迁移期保留）。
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
        async with self._conn.execute(
            f"SELECT COUNT(*) FROM turns WHERE {clause}", values
        ) as cursor:
            total = (await cursor.fetchone())[0]
        values.extend([limit, offset])
        async with self._conn.execute(
            f"SELECT * FROM turns WHERE {clause} ORDER BY rowid DESC LIMIT ? OFFSET ?",
            values,
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows], total

    async def update_turn(self, turn_id: str, **fields: Any) -> None:
        """按字段更新 turn 行（列名经白名单强校验，动态拼列只拼白名单内的列）。"""
        if not fields:
            return
        unknown = set(fields) - TURN_UPDATABLE_COLUMNS
        if unknown:
            raise ValueError(f"turn 不允许更新这些列：{sorted(unknown)}")
        columns = ", ".join(f"{name} = ?" for name in fields)
        values = [*fields.values(), turn_id]
        await self._conn.execute(f"UPDATE turns SET {columns} WHERE turn_id = ?", values)
        await self._commit()

    async def mark_nonterminal_incomplete(self, error_code: str, finished_at: str) -> int:
        """启动恢复（D14）：非终态 turn 批量置 incomplete，返回受影响行数。

        例外（§4.10.3）：含 declared 等待的 turn 保持 running——人工仍可
        提交、流程继续。agent_question 的等待有进程（重启后进程必然死
        掉），不在例外内 → 置 incomplete。
        """
        cursor = await self._conn.execute(
            "UPDATE turns SET status = 'incomplete', error_code = ?, finished_at = ?"
            " WHERE status IN (?, ?)"
            " AND turn_id NOT IN"
            " (SELECT turn_id FROM jobs WHERE status = 'waiting_human'"
            "  AND (wait_kind IS NULL OR wait_kind = ?))",
            (error_code, finished_at, *NONTERMINAL_STATUSES, WAIT_KIND_DECLARED),
        )
        await self._commit()
        return cursor.rowcount or 0

    # ---- job（步骤执行行；C1 起简单 turn 也有隐式 _main job） ----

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
        wait_kind: str | None = None,
        waiting_request_json: str | None = None,
    ) -> None:
        """插入 job 行（pending 起步；prompt 原文存 JSON，复现依据）。

        wait_kind 只在等待中的 job 上有值（declared = 模板声明的人工步骤
        等待；agent_question = agent 请求暂停）；waiting_request_json 同
        理——等待中的人工请求原文（declared 路径由引擎从步骤 config 与
        marker 契约合成，agent_question 路径由 baton 事件原文写入）。
        """
        await self._conn.execute(
            "INSERT INTO jobs(job_id, turn_id, session_id, kind, step_id, iteration,"
            " seq, provider, agent, workdir, conversation, thought_level, prompt_json,"
            " status, created_at, wait_kind, waiting_request_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                prompt_json,
                status,
                created_at,
                wait_kind,
                waiting_request_json,
            ),
        )
        await self._commit()

    async def get_job(self, job_id: str) -> dict[str, Any] | None:
        """按 id 取 job 行（无则 None）。"""
        async with self._conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)) as cursor:
            row = await cursor.fetchone()
        return _row_to_dict(row, cursor) if row is not None else None

    async def list_jobs_by_turn(self, turn_id: str) -> list[dict[str, Any]]:
        """turn 的 job 行列表（按 seq 升序；执行顺序即 seq 顺序）。"""
        async with self._conn.execute(
            "SELECT * FROM jobs WHERE turn_id = ? ORDER BY seq", (turn_id,)
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows]

    async def update_job(self, job_id: str, **fields: Any) -> None:
        """按字段更新 job 行（列名经白名单强校验，同 update_turn）。"""
        if not fields:
            return
        unknown = set(fields) - JOB_UPDATABLE_COLUMNS
        if unknown:
            raise ValueError(f"job 不允许更新这些列：{sorted(unknown)}")
        columns = ", ".join(f"{name} = ?" for name in fields)
        values = [*fields.values(), job_id]
        await self._conn.execute(f"UPDATE jobs SET {columns} WHERE job_id = ?", values)
        await self._commit()

    async def mark_nonterminal_jobs_incomplete(self, error_code: str, finished_at: str) -> int:
        """启动恢复：非终态 job 批量置 incomplete，返回受影响行数。

        例外（§4.10.3）：declared 等待的 job 没有进程、没有在途计算，
        重启后保持等待。agent_question 等待的 job 有进程（重启后必然死
        掉）→ 置 incomplete，等待信息同时清空。
        """
        cursor = await self._conn.execute(
            "UPDATE jobs SET status = 'incomplete', error_code = ?, finished_at = ?,"
            " wait_kind = NULL, waiting_request_json = NULL"
            " WHERE status IN (?, ?) OR (status = 'waiting_human' AND wait_kind = ?)",
            (error_code, finished_at, *NONTERMINAL_STATUSES, WAIT_KIND_AGENT_QUESTION),
        )
        await self._commit()
        return cursor.rowcount or 0

    async def get_last_turn(self, session_id: str) -> dict[str, Any] | None:
        """会话最近的一个 turn（桥接判定用；无则 None）。"""
        async with self._conn.execute(
            "SELECT * FROM turns WHERE session_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (session_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return _row_to_dict(row, cursor) if row is not None else None

    async def get_waiting_human_job(self, turn_id: str) -> dict[str, Any] | None:
        """turn 的 waiting_human job（人工确认节点的在途等待；无则 None）。"""
        async with self._conn.execute(
            "SELECT * FROM jobs WHERE turn_id = ? AND kind = 'step'"
            " AND status = 'waiting_human' ORDER BY seq DESC LIMIT 1",
            (turn_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return _row_to_dict(row, cursor) if row is not None else None

    async def complete_human_job(
        self, job_id: str, *, output_json: str | None, finished_at: str
    ) -> bool:
        """人工提交落定：waiting_human → completed（状态守卫防重复提交）。

        返回 False 表示该 job 已不在等待（重复 / 迟到提交）。
        """
        cursor = await self._conn.execute(
            "UPDATE jobs SET status = 'completed', output_json = ?, finished_at = ?,"
            " wait_kind = NULL, waiting_request_json = NULL"
            " WHERE job_id = ? AND status = 'waiting_human'",
            (output_json, finished_at, job_id),
        )
        await self._commit()
        return bool(cursor.rowcount)

    async def cancel_waiting_human_job(self, job_id: str, *, finished_at: str) -> bool:
        """等待取消落定：waiting_human → cancelled（状态守卫，§4.10.3）。

        返回 False 表示该 job 已被并发提交落定（completed）——调用方应忽略
        超时 / 取消标记，按 completed 继续。
        """
        cursor = await self._conn.execute(
            "UPDATE jobs SET status = 'cancelled', finished_at = ?,"
            " wait_kind = NULL, waiting_request_json = NULL"
            " WHERE job_id = ? AND status = 'waiting_human'",
            (finished_at, job_id),
        )
        await self._commit()
        return bool(cursor.rowcount)

    async def resume_waiting_agent_job(self, job_id: str) -> bool:
        """agent 提问的等待被应答：waiting_human → running（状态守卫）。

        只处理 wait_kind=agent_question 的等待（模板声明的人工步骤等待不
        走这条路径——它由 complete_human_job 落定为 completed）。
        返回 False 表示该 job 已不在等待（重复提交 / 已被取消）。
        """
        cursor = await self._conn.execute(
            "UPDATE jobs SET status = 'running', wait_kind = NULL,"
            " waiting_request_json = NULL"
            " WHERE job_id = ? AND status = 'waiting_human' AND wait_kind = ?",
            (job_id, WAIT_KIND_AGENT_QUESTION),
        )
        await self._commit()
        return bool(cursor.rowcount)

    async def enter_waiting_agent_job(self, job_id: str, *, waiting_request_json: str) -> bool:
        """agent 提问的等待：running → waiting_human（状态守卫）。

        只有还在运行中的 job 才能进入等待——agent 已经自行收尾（终态已
        写入）时不再进入等待。返回 False 表示没有进入等待。
        """
        cursor = await self._conn.execute(
            "UPDATE jobs SET status = 'waiting_human', wait_kind = ?,"
            " waiting_request_json = ?"
            " WHERE job_id = ? AND status = 'running'",
            (WAIT_KIND_AGENT_QUESTION, waiting_request_json, job_id),
        )
        await self._commit()
        return bool(cursor.rowcount)

    async def leave_waiting_agent_job(self, job_id: str) -> bool:
        """不再等人工：waiting_human → running（状态守卫）。

        提问次数超限改走终止决定时用得上。返回 False 表示该 job 已经不在
        等待（agent 已自行收尾）。
        """
        cursor = await self._conn.execute(
            "UPDATE jobs SET status = 'running', wait_kind = NULL,"
            " waiting_request_json = NULL"
            " WHERE job_id = ? AND status = 'waiting_human' AND wait_kind = ?",
            (job_id, WAIT_KIND_AGENT_QUESTION),
        )
        await self._commit()
        return bool(cursor.rowcount)

    async def list_job_messages(
        self, turn_id: str, job_id: str, *, role: str | None = None, origin: str | None = None
    ) -> list[dict[str, Any]]:
        """job 归因的消息（按全局 id 升序；契约提取与人工输入的取数来源）。"""
        query = "SELECT * FROM messages WHERE turn_id = ? AND job_id = ?"
        values: list[Any] = [turn_id, job_id]
        if role is not None:
            query += " AND role = ?"
            values.append(role)
        if origin is not None:
            query += " AND origin = ?"
            values.append(origin)
        query += " ORDER BY id"
        async with self._conn.execute(query, values) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows]

    async def get_job_response_text(self, turn_id: str, job_id: str) -> str | None:
        """job 的最终 response 全文。

        agent 步骤取最终 assistant 消息；human 步骤取其物化记录
        （role=user、origin=human 的归因消息）。都没有则 None。
        """
        messages = await self.list_job_messages(turn_id, job_id, role="assistant")
        if messages:
            return messages[-1]["content_text"]
        human_messages = await self.list_job_messages(turn_id, job_id, role="user", origin="human")
        return human_messages[-1]["content_text"] if human_messages else None

    # ---- artifact（产物；行键 (turn, name)，§4.4 / §7） ----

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
    ) -> None:
        """写入产物：overwrite 覆盖该行；append 由调用方读旧值拼接后整体写回。"""
        await self._conn.execute(
            "INSERT INTO artifacts(turn_id, session_id, name, job_id, formatted,"
            " format_json, update_mode, content, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(turn_id, name) DO UPDATE SET"
            " job_id = excluded.job_id, formatted = excluded.formatted,"
            " format_json = excluded.format_json, update_mode = excluded.update_mode,"
            " content = excluded.content",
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
            ),
        )
        await self._commit()

    async def get_artifact(self, turn_id: str, name: str) -> dict[str, Any] | None:
        """按 (turn, name) 取产物行（无则 None）。"""
        async with self._conn.execute(
            "SELECT * FROM artifacts WHERE turn_id = ? AND name = ?",
            (turn_id, name),
        ) as cursor:
            row = await cursor.fetchone()
        return _row_to_dict(row, cursor) if row is not None else None

    async def list_artifacts(self, turn_id: str) -> list[dict[str, Any]]:
        """turn 的产物行（按 name 排序）。"""
        async with self._conn.execute(
            "SELECT * FROM artifacts WHERE turn_id = ? ORDER BY name", (turn_id,)
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows]

    # ---- job_transitions（转移决策审计，§7） ----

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
        """插入一次转移评估记录（审计与排障；无命中 matched=NULL）。

        测试夹具用（test_resume.py 造转移审计行）；运行期一律走
        record_transition_with_activations（转移审计与激活登记同事务）。
        """
        await self._conn.execute(
            "INSERT INTO job_transitions(turn_id, from_job_id, step_id, matched,"
            " detail_json, next_step_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (turn_id, from_job_id, step_id, matched, detail_json, next_step_id, created_at),
        )
        await self._commit()

    async def list_job_transitions_by_turn(self, turn_id: str) -> list[dict[str, Any]]:
        """turn 的转移审计行（按 id 升序 = 评估顺序）。"""
        async with self._conn.execute(
            "SELECT * FROM job_transitions WHERE turn_id = ? ORDER BY id", (turn_id,)
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows]

    async def list_job_transitions_page(
        self, turn_id: str, limit: int, offset: int
    ) -> tuple[list[dict[str, Any]], int]:
        """turn 的转移审计行（按 id 升序 = 评估顺序，分页），返回 (当前页行, 总数)。

        W8 查询端点用；引擎内部接续仍用全量版 list_job_transitions_by_turn。
        """
        async with self._conn.execute(
            "SELECT COUNT(*) FROM job_transitions WHERE turn_id = ?", (turn_id,)
        ) as cursor:
            total = (await cursor.fetchone())[0]
        async with self._conn.execute(
            "SELECT * FROM job_transitions WHERE turn_id = ? ORDER BY id LIMIT ? OFFSET ?",
            (turn_id, limit, offset),
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows], total

    # ---- job_activations（激活登记，编排汇聚 T1） ----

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
        """转移审计行 + 本次评估产生的激活登记行，同一事务提交。

        两笔记录要么都在、要么都不在（BEGIN IMMEDIATE … COMMIT，中途异常
        整体回滚）——消除"审计已写、激活未写"的崩溃窗口。activations 每项
        含 wave_seq / source_job_id / target_step_id / state / created_at。
        返回激活登记行的 id 列表（按传入顺序）。

        T3：并行轮的多个分支可能同时完成评估——显式事务经 asyncio 锁串行
        化（单连接单线程，锁只保证 BEGIN/COMMIT 不嵌套）。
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
                await conn.execute(
                    "INSERT INTO job_transitions(turn_id, from_job_id, step_id, matched,"
                    " detail_json, next_step_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        turn_id,
                        from_job_id,
                        step_id,
                        matched,
                        detail_json,
                        next_step_id,
                        created_at,
                    ),
                )
                ids: list[int] = []
                for act in activations:
                    cursor = await conn.execute(
                        "INSERT INTO job_activations(turn_id, seq, wave_seq, source_job_id,"
                        " target_step_id, state, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            turn_id,
                            act["seq"],
                            act["wave_seq"],
                            act["source_job_id"],
                            act["target_step_id"],
                            act["state"],
                            act["created_at"],
                        ),
                    )
                    ids.append(cursor.lastrowid)
            except BaseException:
                self._in_explicit_txn = False
                # 无活动事务时回滚会再抛——吞掉，不掩盖原始异常
                with contextlib.suppress(Exception):
                    await conn.execute("ROLLBACK")
                raise
            self._in_explicit_txn = False
            await conn.execute("COMMIT")
            return ids

    async def list_job_activations_by_turn(self, turn_id: str) -> list[dict[str, Any]]:
        """turn 的激活登记行（按 seq 升序 = 登记顺序）。"""
        async with self._conn.execute(
            "SELECT * FROM job_activations WHERE turn_id = ? ORDER BY seq", (turn_id,)
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows]

    async def update_job_activation_state(self, activation_id: int, state: str) -> None:
        """更新激活登记的状态（pending → entered；voided 自 T2 使用）。"""
        await self._conn.execute(
            "UPDATE job_activations SET state = ? WHERE id = ?", (state, activation_id)
        )
        await self._commit()

    # ---- 事件 ----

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
    ) -> bool:
        """事件去重落库：event_id 唯一约束兜底。返回 False 表示重复（安静丢弃）。"""
        try:
            await self._conn.execute(
                "INSERT INTO events(event_id, turn_id, session_id, event, ts,"
                " payload_json, job_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    event_id,
                    turn_id,
                    session_id,
                    event,
                    ts,
                    json.dumps(payload, ensure_ascii=False),
                    job_id,
                ),
            )
        except aiosqlite.IntegrityError:
            await self._conn.rollback()
            return False
        await self._commit()
        return True

    async def get_events(self, turn_id: str) -> list[dict[str, Any]]:
        """按到达序（seq）取 turn 的全部原始事件（测试与排障用）。"""
        async with self._conn.execute(
            "SELECT * FROM events WHERE turn_id = ? ORDER BY seq", (turn_id,)
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows]

    async def list_events(
        self, turn_id: str, *, after_seq: int = 0, limit: int
    ) -> list[dict[str, Any]]:
        """turn 的原始事件顺序翻页（seq > after_seq，升序；§8.3 events 接口）。"""
        async with self._conn.execute(
            "SELECT * FROM events WHERE turn_id = ? AND seq > ? ORDER BY seq LIMIT ?",
            (turn_id, after_seq, limit),
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows]

    # ---- 消息 / 工具调用（S2 历史接口读取；user prompt 发布时落库） ----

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
    ) -> None:
        """插入消息行（user prompt：origin=podium；聚合闭合：origin=agent）。

        返回消息行 id（推送帧 / 历史条目的主键）。
        """
        cursor = await self._conn.execute(
            "INSERT INTO messages(turn_id, session_id, message_id, role, subagent, origin,"
            " content_json, content_text, synthetic_message_id, started_at, ended_at, job_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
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
            ),
        )
        await self._commit()
        return int(cursor.lastrowid or 0)

    async def list_messages_by_turn(
        self, turn_id: str, limit: int, offset: int
    ) -> tuple[list[dict[str, Any]], int]:
        """turn 的消息（按全局 id 升序，分页），返回 (当前页行, 总数)。"""
        async with self._conn.execute(
            "SELECT COUNT(*) FROM messages WHERE turn_id = ?", (turn_id,)
        ) as cursor:
            total = (await cursor.fetchone())[0]
        async with self._conn.execute(
            "SELECT * FROM messages WHERE turn_id = ? ORDER BY id LIMIT ? OFFSET ?",
            (turn_id, limit, offset),
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows], total

    async def list_messages_by_session(
        self, session_id: str, limit: int, offset: int
    ) -> tuple[list[dict[str, Any]], int]:
        """会话全量历史（跨 turn 按消息 id 排序，分页），返回 (当前页行, 总数)。"""
        async with self._conn.execute(
            "SELECT COUNT(*) FROM messages WHERE session_id = ?", (session_id,)
        ) as cursor:
            total = (await cursor.fetchone())[0]
        async with self._conn.execute(
            "SELECT * FROM messages WHERE session_id = ? ORDER BY id LIMIT ? OFFSET ?",
            (session_id, limit, offset),
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows], total

    async def list_tool_calls(self, turn_id: str) -> list[dict[str, Any]]:
        """turn 的工具调用快照（按主键序）。"""
        async with self._conn.execute(
            "SELECT * FROM tool_calls WHERE turn_id = ? ORDER BY tool_call_id", (turn_id,)
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows]

    # ---- 用量统计（W7 / T8：GET /api/stats 的取数；聚合计算在 api/stats.py） ----

    async def stats_turn_rows(self, since: str) -> list[dict[str, Any]]:
        """统计用 turn 行（created_at >= since，上限 30 天窗口用）：只取四列。

        只取统计需要的四列；窗口过滤在 SQL 侧做（created_at 有索引），
        分组与求和在 Python 侧做（不依赖 SQLite 的 JSON 函数）。
        """
        async with self._conn.execute(
            "SELECT created_at, status, provider, usage_json FROM turns WHERE created_at >= ?",
            (since,),
        ) as cursor:
            return [
                {
                    "created_at": row[0],
                    "status": row[1],
                    "provider": row[2],
                    "usage_json": row[3],
                }
                for row in await cursor.fetchall()
            ]

    async def stats_job_rows(self, since: str) -> list[dict[str, Any]]:
        """统计用 job 行（created_at >= since，7 天窗口用）：只取 kind / created_at 两列。"""
        async with self._conn.execute(
            "SELECT kind, created_at FROM jobs WHERE created_at >= ?", (since,)
        ) as cursor:
            return [{"kind": row[0], "created_at": row[1]} for row in await cursor.fetchall()]

    async def stats_session_snapshot(self) -> dict[str, int]:
        """会话在途状态快照（当前时点，无窗口）。

        total = 会话表行数；active = 有在途 turn（pending / running）的会话数；
        waiting = 在途 turn 且任一 job 处于 waiting_human（wait_kind 非空）的
        会话数（waiting 是 active 的子集）。
        """
        async with self._conn.execute("SELECT COUNT(*) FROM sessions") as cursor:
            total = (await cursor.fetchone())[0]
        async with self._conn.execute(
            "SELECT COUNT(DISTINCT session_id) FROM turns WHERE status IN (?, ?)",
            NONTERMINAL_STATUSES,
        ) as cursor:
            active = (await cursor.fetchone())[0]
        async with self._conn.execute(
            "SELECT COUNT(DISTINCT t.session_id) FROM turns t"
            " WHERE t.status IN (?, ?) AND EXISTS ("
            " SELECT 1 FROM jobs j WHERE j.turn_id = t.turn_id"
            " AND j.status = 'waiting_human' AND j.wait_kind IS NOT NULL)",
            NONTERMINAL_STATUSES,
        ) as cursor:
            waiting = (await cursor.fetchone())[0]
        return {"total": total, "active": active, "waiting": waiting}

    # ---- metadata 缓存（S5：provider metadata 采集落库，§7.1） ----

    async def get_fresh_metadata_snapshot(
        self, cache_key: str, *, ttl: int, now: str
    ) -> dict[str, Any] | None:
        """读缓存：TTL 内返回 payload（已解析）；无 / 过期返回 None。"""
        async with self._conn.execute(
            "SELECT payload_json, collected_at FROM metadata_snapshots WHERE cache_key = ?",
            (cache_key,),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None
        collected_at = _parse_iso_ts(row[1])
        now_dt = _parse_iso_ts(now)
        if (now_dt - collected_at).total_seconds() > ttl:
            return None
        return json.loads(row[0])

    async def upsert_metadata_snapshots(self, rows: list[dict[str, Any]]) -> None:
        """批量覆盖写缓存行（全量行 + 逐条目行，§7.3）。"""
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

    async def list_provider_summaries(self) -> list[dict[str, Any]]:
        """provider 清单汇总（每 provider 取最新一条，按名排序；§8.3 轻量接口）。"""
        async with self._conn.execute(
            "SELECT provider, payload_json, collected_at FROM metadata_snapshots"
            " WHERE provider != ''"
            " AND collected_at = (SELECT MAX(collected_at) FROM metadata_snapshots s2"
            "     WHERE s2.provider = metadata_snapshots.provider)"
            " ORDER BY provider"
        ) as cursor:
            rows = await cursor.fetchall()
        return [
            {
                "provider": row[0],
                "ok": bool(json.loads(row[1]).get("ok")),
                "collected_at": row[2],
            }
            for row in rows
        ]

    async def upsert_tool_call(self, row: dict[str, Any]) -> None:
        """工具调用覆盖写（§7.3：每条 tool_call 事件就是完整快照）。

        started_at 取首见时刻（COALESCE 保留）；ended_at 只在快照到达终态时记账。
        """
        import json as json_module

        await self._conn.execute(
            "INSERT INTO tool_calls(turn_id, tool_call_id, session_id, title, name, kind,"
            " action, targets_json, status, background, content_json, locations_json,"
            " raw_json, started_at, ended_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(turn_id, tool_call_id) DO UPDATE SET"
            " title = excluded.title, name = excluded.name, kind = excluded.kind,"
            " action = excluded.action, targets_json = excluded.targets_json,"
            " status = excluded.status, background = excluded.background,"
            " content_json = excluded.content_json, locations_json = excluded.locations_json,"
            " raw_json = excluded.raw_json,"
            " started_at = COALESCE(tool_calls.started_at, excluded.started_at),"
            " ended_at = CASE WHEN excluded.status IN ('completed', 'failed', 'cancelled')"
            " THEN excluded.started_at ELSE NULL END",
            (
                row["turn_id"],
                row["tool_call_id"],
                row["session_id"],
                row["title"],
                row["name"],
                row["kind"],
                row["action"],
                json_module.dumps(row["targets"], ensure_ascii=False),
                row["status"],
                1 if row["background"] else 0,
                json_module.dumps(row["content"], ensure_ascii=False)
                if row["content"] is not None
                else None,
                json_module.dumps(row["locations"], ensure_ascii=False)
                if row["locations"] is not None
                else None,
                json_module.dumps(row["raw"], ensure_ascii=False)
                if row["raw"] is not None
                else None,
                row["ts"],
                row["ts"],
            ),
        )
        await self._commit()

    # ---- 模板（编排定义，数据库为权威来源；§4.5 / §7） ----

    async def insert_template(
        self, *, name: str, version: int, body_json: str, created_at: str, updated_at: str
    ) -> None:
        """插入模板行（创建时 version=1；重名由主键约束拒绝，调用方先查重）。"""
        await self._conn.execute(
            "INSERT INTO templates(name, version, body_json, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (name, version, body_json, created_at, updated_at),
        )
        await self._commit()

    async def get_template(self, name: str) -> dict[str, Any] | None:
        """按名取模板行（无则 None）。"""
        async with self._conn.execute("SELECT * FROM templates WHERE name = ?", (name,)) as cursor:
            row = await cursor.fetchone()
        return _row_to_dict(row, cursor) if row is not None else None

    async def list_templates(self, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
        """模板列表（按名排序，分页），返回 (当前页行, 总数)。"""
        async with self._conn.execute("SELECT COUNT(*) FROM templates") as cursor:
            total = (await cursor.fetchone())[0]
        async with self._conn.execute(
            "SELECT * FROM templates ORDER BY name LIMIT ? OFFSET ?", (limit, offset)
        ) as cursor:
            rows = await cursor.fetchall()
        return [_row_to_dict(row, cursor) for row in rows], total

    async def update_template(
        self, *, name: str, version: int, body_json: str, updated_at: str
    ) -> bool:
        """覆盖更新模板（version 自增由调用方传入；行不存在返回 False）。"""
        cursor = await self._conn.execute(
            "UPDATE templates SET version = ?, body_json = ?, updated_at = ? WHERE name = ?",
            (version, body_json, updated_at, name),
        )
        await self._commit()
        return bool(cursor.rowcount)

    async def delete_template(self, name: str) -> bool:
        """删除模板（行不存在返回 False）。"""
        cursor = await self._conn.execute("DELETE FROM templates WHERE name = ?", (name,))
        await self._commit()
        return bool(cursor.rowcount)

    # ---- binding ----

    async def get_binding(
        self, session_id: str, provider: str, conversation: str = "main"
    ) -> str | None:
        """查询 binding：命中返回 agent_session_id；查无返回 None。

        conversation 是对话槽位（schema v2）；不传即主槽 main，行为与 v1 一致。
        """
        async with self._conn.execute(
            "SELECT agent_session_id FROM bindings"
            " WHERE session_id = ? AND provider = ? AND conversation = ?",
            (session_id, provider, conversation),
        ) as cursor:
            row = await cursor.fetchone()
        return str(row[0]) if row is not None else None

    async def put_binding(
        self,
        session_id: str,
        provider: str,
        agent_session_id: str,
        updated_at: str,
        conversation: str = "main",
    ) -> None:
        """写回 binding（键 = (session_id, provider, conversation)，覆盖写）。"""
        await self._conn.execute(
            "INSERT INTO bindings(session_id, provider, agent_session_id, updated_at,"
            " conversation) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(session_id, provider, conversation) DO UPDATE SET"
            " agent_session_id = excluded.agent_session_id, updated_at = excluded.updated_at",
            (session_id, provider, agent_session_id, updated_at, conversation),
        )
        await self._commit()
