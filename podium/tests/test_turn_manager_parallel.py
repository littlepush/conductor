"""T3 管理层多在途单测（§4.3.3 / §8.4 项 3 / 4 / 12 的管理层部分）。

覆盖：_active 多值化（会话 → 上下文集合；adopt 追加 / release 移除 / 空闲
清理）、attach 按令牌归属（resolve_token）、取消多播（全部上下文下发命令
或终止进程）、人工等待器按 job 存放（两个分支各自等待、各自应答）。
"""

from __future__ import annotations

import asyncio
import secrets

import pytest
import pytest_asyncio

from podium.bus import Bus
from podium.conductor.engine import OrchestrationHandle
from podium.conductor.jobs import ActiveTurn
from podium.db import Database
from podium.ids import now_ts
from podium.store import Store
from podium.turn_manager import TurnManager


@pytest_asyncio.fixture
async def env(tmp_path):
    db = Database(tmp_path / "tm.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    await store.insert_session(session_id="cs_m", created_at=now_ts())
    manager = TurnManager(store, Bus(), baton_exec="true")
    yield store, manager
    await db.close()


def make_ctx(
    turn_id: str, job_id: str | None, handle: OrchestrationHandle | None = None
) -> ActiveTurn:
    return ActiveTurn(
        turn_id=turn_id,
        session_id="cs_m",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[],
        token=secrets.token_urlsafe(32),
        created_at=now_ts(),
        job_id=job_id,
        job_provider="fake",
        conversation=job_id,
        orchestration=handle,
    )


class _FakeConnection:
    """桩连接：记录下发的命令帧。"""

    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, frame: dict) -> None:
        self.sent.append(frame)


class _FakeProcess:
    """桩进程：terminate 标记被杀。"""

    def __init__(self) -> None:
        self.returncode: int | None = None
        self.killed = False

    def terminate(self) -> None:
        self.killed = True


@pytest.mark.asyncio
async def test_active_map_multivalue_adopt_release(env) -> None:
    """_active 多值化：同会话多个在途上下文并存（占位 + 并行分支），
    adopt 追加、release 移除、全部释放后锁字典清理。"""
    store, manager = env
    handle = OrchestrationHandle()
    placeholder = make_ctx("tn_1", None, handle)
    branch_a = make_ctx("tn_1", "job_a", handle)
    branch_b = make_ctx("tn_1", "job_b", handle)
    manager.adopt_job_context(placeholder)
    manager.adopt_job_context(branch_a)
    manager.adopt_job_context(branch_b)
    assert len(manager.active_contexts("cs_m")) == 3
    assert manager.active_count == 3
    assert manager.active_turn_by_id("tn_1") is not None
    assert manager.job_context("tn_1", "job_b") is branch_b
    # 逐个释放：互不覆盖（T3 前的单值映射会在这里丢上下文）
    manager.release_job_context(branch_a)
    assert manager.job_context("tn_1", "job_a") is None
    assert manager.job_context("tn_1", "job_b") is branch_b
    manager.release_job_context(branch_b)
    manager.release_job_context(placeholder)
    assert manager.active_contexts("cs_m") == []
    assert manager.active_count == 0
    assert "cs_m" not in manager._locks  # noqa: SLF001 - 空闲清理


@pytest.mark.asyncio
async def test_resolve_token_per_branch(env) -> None:
    """attach 按令牌归属：两个同 provider 分支各持令牌，互不覆盖。"""
    _store, manager = env
    handle = OrchestrationHandle()
    branch_a = make_ctx("tn_1", "job_a", handle)
    branch_b = make_ctx("tn_1", "job_b", handle)
    manager.adopt_job_context(branch_a)
    manager.adopt_job_context(branch_b)
    assert manager.resolve_token(branch_a.token) is branch_a
    assert manager.resolve_token(branch_b.token) is branch_b


@pytest.mark.asyncio
async def test_cancel_multicasts_to_all_contexts(env) -> None:
    """取消多播：置位编排句柄标记 + 全部在途上下文逐个下发命令 / 终止进程；
    返回手段取最高优先级（任一上下文走了命令通道即报 "command"，与遍历
    顺序无关）。"""
    _store, manager = env
    handle = OrchestrationHandle()
    branch_a = make_ctx("tn_1", "job_a", handle)
    branch_b = make_ctx("tn_1", "job_b", handle)
    branch_a.connection = _FakeConnection()
    branch_b.process = _FakeProcess()
    manager.adopt_job_context(branch_a)
    manager.adopt_job_context(branch_b)
    via = await manager.cancel(branch_a)
    assert handle.user_cancel_requested is True
    assert via == "command"  # 有连接的分支走命令路径（优先级最高）
    assert branch_a.connection.sent[0]["cmd"] == "cancel_turn"
    assert branch_b.process.killed is True  # 无连接分支 SIGTERM 兜底


@pytest.mark.asyncio
async def test_cancel_via_sigterm_when_no_connection(env) -> None:
    """全部上下文均无活动连接：多播 SIGTERM 兜底，返回 "sigterm"。"""
    _store, manager = env
    handle = OrchestrationHandle()
    branch_a = make_ctx("tn_1", "job_a", handle)
    branch_b = make_ctx("tn_1", "job_b", handle)
    branch_a.process = _FakeProcess()
    branch_b.process = _FakeProcess()
    manager.adopt_job_context(branch_a)
    manager.adopt_job_context(branch_b)
    via = await manager.cancel(branch_a)
    assert via == "sigterm"
    assert branch_a.process.killed is True and branch_b.process.killed is True


@pytest.mark.asyncio
async def test_human_waiters_keyed_by_job(env) -> None:
    """人工等待器按 job 存放：两个分支同时等待，各自提交各自唤醒，
    互不串扰；取消 / 放弃按 turn 多播。"""
    store, manager = env
    _engine = manager._engine  # noqa: SLF001 - 等待器登记在引擎上
    engine = _engine
    loop = asyncio.get_running_loop()
    fut_a: asyncio.Future = loop.create_future()
    fut_b: asyncio.Future = loop.create_future()
    engine._human_waiters["job_a"] = ("tn_1", fut_a)  # noqa: SLF001
    engine._human_waiters["job_b"] = ("tn_1", fut_b)  # noqa: SLF001
    assert engine.has_human_waiter("tn_1")
    # 精确提交：只唤醒对应 job 的等待器
    assert engine.resolve_human_input("tn_1", {"text": "给 a"}, job_id="job_a")
    assert fut_a.result() == {"text": "给 a"}
    assert not fut_b.done()
    # 放弃等待按 turn 多播（取消 / 关停路径）
    engine.abandon_human_waiters("tn_1")
    assert fut_b.result() is None
    assert not engine.has_human_waiter("tn_1")
