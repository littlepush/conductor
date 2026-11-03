"""每连接事件入库管道测试（internal/ingest.py；2026-11-03 读帧与写库解耦）。

覆盖：成批写库后按序应用（顺序不因成批而乱）；重复帧的标志正确传递；
消费协程异常时关闭连接（baton 重连整体重发的语义）；停止哨兵在批量取帧
窗口被取到也能正确收尾（真实 bug 回归：哨兵曾被卷进批次）。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from podium.db import Database
from podium.ids import new_session_id, new_turn_id
from podium.internal.ingest import EventIngestor
from podium.store import Store


async def _make_store(tmp_path: Path) -> tuple[Database, Store]:
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    return db, Store(db.connection)


def _frame(event_id: str, event: str = "notice") -> dict:
    return {
        "frame": "event",
        "protocol": 1,
        "event": event,
        "event_id": event_id,
        "ts": "2026-11-03T00:00:00.000Z",
        "session_id": "cs_x",
        "provider": "fake",
        "data": {},
    }


class _Recorder:
    """应用回调的记录器：可注入异常（第 n 次调用抛出）。"""

    def __init__(self, fail_on: set[str] | None = None) -> None:
        self.calls: list[tuple[str, bool]] = []
        self.fail_on = fail_on or set()

    async def __call__(self, message: dict, inserted: bool) -> None:
        event_id = str(message.get("event_id"))
        if event_id in self.fail_on:
            raise RuntimeError(f"注入的应用失败：{event_id}")
        self.calls.append((event_id, inserted))


async def _run_ingestor(
    store: Store,
    frames: list[dict],
    *,
    recorder: _Recorder | None = None,
) -> tuple[_Recorder, BaseException | None]:
    """把一串帧灌进管道跑到停止，返回（记录器，失败异常或 None）。"""
    recorder = recorder or _Recorder()
    turn_id = new_turn_id()
    session_id = new_session_id()
    failures: list[BaseException] = []

    async def close_connection(_exc: BaseException) -> None:
        failures.append(_exc)

    ingestor = EventIngestor(
        store=store,
        turn_id=turn_id,
        session_id=session_id,
        job_id=None,
        apply_event=recorder,
        close_connection=close_connection,
    )
    ingestor.start()
    for frame in frames:
        await ingestor.put(frame)
    await ingestor.stop_and_drain()
    return recorder, (failures[0] if failures else None)


@pytest.mark.asyncio
async def test_batching_preserves_order_and_persists(tmp_path: Path) -> None:
    """多帧一次性灌入：按序应用、全部持久化、顺序与入队一致。"""
    db, store = await _make_store(tmp_path)
    try:
        frames = [_frame(f"ev_{i}") for i in range(50)]
        recorder, failure = await _run_ingestor(store, frames)
        assert failure is None
        # 应用顺序 = 入队顺序，全部首次写入
        assert [event_id for event_id, _ in recorder.calls] == [f"ev_{i}" for i in range(50)]
        assert all(inserted for _, inserted in recorder.calls)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_duplicate_flag_passed_through(tmp_path: Path) -> None:
    """重复帧（event_id 已存在）：写库返回 False，应用回调收到 inserted=False。"""
    db, store = await _make_store(tmp_path)
    try:
        dup = _frame("ev_dup")
        recorder, failure = await _run_ingestor(store, [dup, dict(dup)])
        assert failure is None
        assert recorder.calls == [("ev_dup", True), ("ev_dup", False)]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_apply_failure_closes_connection(tmp_path: Path) -> None:
    """应用回调抛异常：记录日志 + 关闭连接 + 消费协程退出（不再处理后续帧）。"""
    db, store = await _make_store(tmp_path)
    try:
        recorder = _Recorder(fail_on={"ev_bad"})
        frames = [_frame("ev_bad"), _frame("ev_after")]
        _, failure = await _run_ingestor(store, frames, recorder=recorder)
        # 连接被关闭（携带注入的异常），ev_after 不再被应用
        assert failure is not None
        assert recorder.calls == []
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_stop_sentinel_consumed_mid_batch(tmp_path: Path) -> None:
    """停止哨兵在批量取帧的窗口被取到：本批处理完后正确收尾（真实 bug 回归）。"""
    db, store = await _make_store(tmp_path)
    try:
        recorder = _Recorder()
        frames = [_frame(f"ev_{i}") for i in range(5)]
        ingestor = EventIngestor(
            store=store,
            turn_id=new_turn_id(),
            session_id=new_session_id(),
            job_id=None,
            apply_event=recorder,
            close_connection=lambda _exc: asyncio.sleep(0),
        )
        ingestor.start()
        for frame in frames:
            await ingestor.put(frame)
        # 不等消费协程追上，立刻停止：哨兵大概率落在批量取帧的窗口里
        await ingestor.stop_and_drain()
        # 哨兵之前的帧全部被应用（顺序保持），且没有帧被丢
        assert [event_id for event_id, _ in recorder.calls] == [f"ev_{i}" for i in range(5)]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_put_fails_after_pipeline_failure(tmp_path: Path) -> None:
    """管道死亡后 put 立刻失败：读帧循环不会在无人消费的队列上永久阻塞。"""
    db, store = await _make_store(tmp_path)
    try:
        recorder = _Recorder(fail_on={"ev_bad"})

        async def close_connection(_exc: BaseException) -> None:
            return None

        ingestor = EventIngestor(
            store=store,
            turn_id=new_turn_id(),
            session_id=new_session_id(),
            job_id=None,
            apply_event=recorder,
            close_connection=close_connection,
        )
        ingestor.start()
        await ingestor.put(_frame("ev_bad"))
        # 等消费协程死亡
        while ingestor._task is None or not ingestor._task.done():  # noqa: SLF001 - 测试断言内部状态
            await asyncio.sleep(0.01)
        with pytest.raises(ConnectionError):
            await ingestor.put(_frame("ev_after"))
    finally:
        await db.close()
