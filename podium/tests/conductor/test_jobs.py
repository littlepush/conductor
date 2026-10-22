"""JobRunner 退出码对账前等事件流排空的单测。

背景：baton 通过 WebSocket 上报 turn_finished，podium 收到事件时才把
stop_reason 写进上下文。进程退出被观测到并不代表这个事件已经处理完，
对账之前必须等事件流排空（连接摘除），否则会把「还没处理」当成「没有」。

覆盖：连接在等待期间被摘除（等待随之结束）/ baton 根本没连上来（跳过等待）
/ 连接一直没摘除（按上限返回，不把对账卡死）/ 重连时旧连接关闭不会提前结束等待。
"""

from __future__ import annotations

import asyncio
import time

import pytest
import pytest_asyncio

from podium.bus import Bus
from podium.conductor.jobs import JobRunner
from podium.db import Database
from podium.ids import now_ts
from podium.store import Store
from podium.turn_manager import ActiveTurn, TurnManager


@pytest_asyncio.fixture
async def store(tmp_path):
    """存储（测试结束关闭连接，aiosqlite 的工作线程不吊住进程）。"""
    db = Database(tmp_path / "jobs.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


@pytest_asyncio.fixture
async def runner(store) -> JobRunner:
    """JobRunner（本组用例只用到等事件排空这一步）。"""
    return JobRunner(store=store, bus=Bus(), baton_exec="baton")


def make_ctx(connection) -> ActiveTurn:
    """一个只带连接的在途上下文（其余字段与本组用例无关）。"""
    return ActiveTurn(
        turn_id="tn_x",
        session_id="cs_x",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[],
        token="tk",
        created_at=now_ts(),
        connection=connection,
    )


@pytest.mark.asyncio
async def test_wait_returns_when_connection_detached(runner) -> None:
    """连接在等待期间被摘除：等待随之结束（这条连接上的帧都处理完了）。"""
    ctx = make_ctx(connection=object())

    async def detach_later() -> None:
        await asyncio.sleep(0.05)
        ctx.connection = None

    detacher = asyncio.get_running_loop().create_task(detach_later())
    started = time.monotonic()
    await runner._wait_event_stream_drained(ctx, timeout=2.0)  # noqa: SLF001 - 单元测试布线
    elapsed = time.monotonic() - started
    await detacher
    assert ctx.connection is None
    assert elapsed < 1.0


@pytest.mark.asyncio
async def test_wait_skips_when_never_connected(runner) -> None:
    """baton 根本没连上来：上下文里没有连接，直接跳过等待。"""
    ctx = make_ctx(connection=None)
    started = time.monotonic()
    await runner._wait_event_stream_drained(ctx, timeout=2.0)  # noqa: SLF001 - 单元测试布线
    assert time.monotonic() - started < 0.1


@pytest.mark.asyncio
async def test_wait_gives_up_after_timeout(runner) -> None:
    """连接一直没摘除：按上限返回，不把退出码对账卡死。"""
    ctx = make_ctx(connection=object())
    started = time.monotonic()
    await runner._wait_event_stream_drained(ctx, timeout=0.2)  # noqa: SLF001 - 单元测试布线
    elapsed = time.monotonic() - started
    assert 0.2 <= elapsed < 1.0


@pytest.mark.asyncio
async def test_wait_survives_old_connection_detach_on_reconnect(runner, store) -> None:
    """重连时旧连接关闭不会提前结束等待：等待跟着新连接走。

    重连会把 ctx.connection 换成新连接，旧连接随后关闭时，摘除动作要认
    「是不是当前登记的那一条」（detach_connection 里的同一性判断），不能把
    新连接的登记清掉。清掉了等待就会提前结束，新连接上还没处理完的帧就
    漏掉了，退出码对账又会读到空的 stop_reason。
    """
    ctx = make_ctx(connection=object())
    old_connection = ctx.connection
    new_connection = object()

    manager = TurnManager(store=store, bus=Bus(), baton_exec="baton")
    manager.attach_connection(ctx, new_connection)  # 重连：挂上新连接

    async def detach_old_then_new() -> None:
        await asyncio.sleep(0.05)
        manager.detach_connection(ctx, old_connection)
        await asyncio.sleep(0.15)
        manager.detach_connection(ctx, new_connection)

    detacher = asyncio.get_running_loop().create_task(detach_old_then_new())
    wait_task = asyncio.get_running_loop().create_task(
        runner._wait_event_stream_drained(ctx, timeout=2.0)  # noqa: SLF001 - 单元测试布线
    )
    # 旧连接摘除之后、新连接摘除之前：等待不该结束，新连接的登记也不该被清掉
    await asyncio.sleep(0.1)
    assert not wait_task.done()
    assert ctx.connection is new_connection
    await detacher
    await asyncio.wait_for(wait_task, timeout=2.0)
    assert ctx.connection is None
