"""每连接事件入库管道测试（internal/ingest.py；2026-11-03 读帧与写库解耦）。

覆盖：成批写库后按序应用（顺序不因成批而乱）；重复帧的标志正确传递；
消费协程异常时关闭连接（baton 重连整体重发的语义）；停止哨兵在批量取帧
窗口被取到也能正确收尾（真实 bug 回归：哨兵曾被卷进批次）；
写确认调度（闭合边界立即确认、无闭合按最小间隔节流、确认位置取批次末帧）。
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


def _chunk(event_id: str, message_id: str) -> dict:
    """一条流式输出帧（闭合判定依据 data.message_id 的变化）。"""
    frame = _frame(event_id, "message_chunk")
    frame["data"] = {"message_id": message_id}
    return frame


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


class _AckRecorder:
    """写确认回调的记录器：(确认位置, 是否下发 ack, 本批闭合 chunk id 列表)。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, bool, list[str]]] = []

    async def __call__(self, last_event_id: str, should_ack: bool, closed: list[str]) -> None:
        self.calls.append((last_event_id, should_ack, list(closed)))


async def _run_ingestor(
    store: Store,
    frames: list[dict],
    *,
    recorder: _Recorder | None = None,
    ack_recorder: _AckRecorder | None = None,
    ack_min_interval: float | None = None,
) -> tuple[_Recorder, BaseException | None]:
    """把一串帧灌进管道跑到停止，返回（记录器，失败异常或 None）。"""
    recorder = recorder or _Recorder()
    turn_id = new_turn_id()
    session_id = new_session_id()
    failures: list[BaseException] = []

    async def close_connection(_exc: BaseException) -> None:
        failures.append(_exc)

    kwargs: dict = {}
    if ack_recorder is not None:
        kwargs["on_persisted"] = ack_recorder
    if ack_min_interval is not None:
        kwargs["ack_min_interval"] = ack_min_interval
    ingestor = EventIngestor(
        store=store,
        turn_id=turn_id,
        session_id=session_id,
        job_id=None,
        apply_event=recorder,
        close_connection=close_connection,
        **kwargs,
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


# ---- 写确认调度（协议 §6 确认应答）----


@pytest.mark.asyncio
async def test_ack_fires_on_message_closure(tmp_path: Path) -> None:
    """闭合边界立即确认：message_id 切换即使远超节流间隔也触发 ack，
    闭合消息的 chunk event_id 随回调交付（打开消息的 chunk 不在列）。

    全部帧先入队再启动消费协程，保证它们落在同一批次里（确定性的批次构造）。
    """
    db, store = await _make_store(tmp_path)
    try:
        acks = _AckRecorder()
        ingestor = EventIngestor(
            store=store,
            turn_id=new_turn_id(),
            session_id=new_session_id(),
            job_id=None,
            apply_event=_Recorder(),
            close_connection=lambda _exc: asyncio.sleep(0),
            on_persisted=acks,
            ack_min_interval=9999.0,
        )
        for event_id, message_id in (("ev_c1", "msg_a"), ("ev_c2", "msg_a"), ("ev_c3", "msg_b")):
            ingestor._queue.put_nowait(_chunk(event_id, message_id))  # noqa: SLF001 - 测试构造批次
        ingestor._queue.put_nowait(_frame("ev_tail"))  # noqa: SLF001 - 测试构造批次
        ingestor.start()
        await ingestor.stop_and_drain()
        # 一个批次一次确认：批次里有闭合边界（msg_a -> msg_b），确认位置取批次末帧；
        # 闭合组只含 msg_a 的 chunk（msg_b 仍打开）
        assert acks.calls == [("ev_tail", True, ["ev_c1", "ev_c2"])]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_ack_throttled_without_closure(tmp_path: Path) -> None:
    """无闭合边界：首批立即确认，节流间隔内的后续批次不再确认。"""
    db, store = await _make_store(tmp_path)
    try:
        acks = _AckRecorder()
        ingestor = EventIngestor(
            store=store,
            turn_id=new_turn_id(),
            session_id=new_session_id(),
            job_id=None,
            apply_event=_Recorder(),
            close_connection=lambda _exc: asyncio.sleep(0),
            on_persisted=acks,
            ack_min_interval=9999.0,
        )
        ingestor.start()
        # 第一批：同一条消息的连续块，无闭合边界，但首批立即确认
        await ingestor.put(_chunk("ev_1", "msg_a"))
        deadline = asyncio.get_running_loop().time() + 5
        while not acks.calls:
            assert asyncio.get_running_loop().time() < deadline, "等首批确认超时"
            await asyncio.sleep(0.01)
        assert acks.calls == [("ev_1", True, [])]
        # 第二批：仍无闭合边界，处于节流间隔内——确认位置推进（回调逐批次触发）
        # 但一律不下发 ack；批次边界随消费节奏浮动，断言只看调度结果
        await ingestor.put(_chunk("ev_2", "msg_a"))
        await ingestor.put(_frame("ev_3"))
        await asyncio.sleep(0.05)
        await ingestor.stop_and_drain()
        assert acks.calls[0] == ("ev_1", True, [])
        assert all(not should_ack for _, should_ack, _ in acks.calls[1:])
        assert acks.calls[-1][0] == "ev_3"
        assert all(closed == [] for _, _, closed in acks.calls)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_ack_every_batch_when_interval_zero(tmp_path: Path) -> None:
    """节流间隔为 0：每个批次都确认（确认位置逐批推进）。"""
    db, store = await _make_store(tmp_path)
    try:
        acks = _AckRecorder()
        ingestor = EventIngestor(
            store=store,
            turn_id=new_turn_id(),
            session_id=new_session_id(),
            job_id=None,
            apply_event=_Recorder(),
            close_connection=lambda _exc: asyncio.sleep(0),
            on_persisted=acks,
            ack_min_interval=0.0,
        )
        ingestor.start()
        for i in range(3):
            await ingestor.put(_chunk(f"ev_{i}", "msg_a"))
            await asyncio.sleep(0.05)
        await ingestor.stop_and_drain()
        assert [last_id for last_id, _, _ in acks.calls] == ["ev_0", "ev_1", "ev_2"]
        assert all(should_ack for _, should_ack, _ in acks.calls)
        assert all(closed == [] for _, _, closed in acks.calls)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_no_ack_callback_is_fine(tmp_path: Path) -> None:
    """未接写确认回调（老形态）：管道照常工作，行为与旧版一致。"""
    db, store = await _make_store(tmp_path)
    try:
        frames = [_chunk("ev_c1", "msg_a"), _chunk("ev_c2", "msg_b")]
        recorder, failure = await _run_ingestor(store, frames)
        assert failure is None
        assert [event_id for event_id, _ in recorder.calls] == ["ev_c1", "ev_c2"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_turn_finished_closes_open_chunk_group(tmp_path: Path) -> None:
    """turn_finished 闭合当前打开的消息：打开消息的 chunk id 进闭合列表（收尾 flush 同源）。"""
    db, store = await _make_store(tmp_path)
    try:
        acks = _AckRecorder()
        ingestor = EventIngestor(
            store=store,
            turn_id=new_turn_id(),
            session_id=new_session_id(),
            job_id=None,
            apply_event=_Recorder(),
            close_connection=lambda _exc: asyncio.sleep(0),
            on_persisted=acks,
            ack_min_interval=9999.0,
        )
        ingestor._queue.put_nowait(_chunk("ev_c1", "msg_a"))  # noqa: SLF001 - 测试构造批次
        ingestor._queue.put_nowait(_frame("ev_finish", "turn_finished"))  # noqa: SLF001 - 测试构造批次
        ingestor.start()
        await ingestor.stop_and_drain()
        assert ("ev_finish", True, ["ev_c1"]) in acks.calls
        # 闭合后打开分组清空：后续不会再重复交付
        assert all("ev_c1" not in closed for _, _, closed in acks.calls[1:] if closed)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_delete_events_by_ids_removes_only_given_rows(tmp_path: Path) -> None:
    """按 event_id 列表删除：只删给定行；空列表直接返回 0。"""
    db, store = await _make_store(tmp_path)
    try:
        frames = [_frame(f"ev_{i}") for i in range(5)]
        recorder, failure = await _run_ingestor(store, frames)
        assert failure is None
        deleted = await store.delete_events_by_ids(["ev_0", "ev_2", "ev_4", "ev_不存在"])
        assert deleted == 3
        # 直接验证剩余行：ev_1 / ev_3 还在
        async with store._conn.execute(  # noqa: SLF001 - 测试断言内部状态
            "SELECT event_id FROM events WHERE event_id LIKE 'ev_%' ORDER BY event_id"
        ) as cursor:
            remaining_ids = [row[0] for row in await cursor.fetchall()]
        assert remaining_ids == ["ev_1", "ev_3"]
        assert await store.delete_events_by_ids([]) == 0
    finally:
        await db.close()
