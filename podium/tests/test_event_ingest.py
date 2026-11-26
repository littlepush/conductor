"""Test event ingest module."""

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
    """Chunk."""
    frame = _frame(event_id, "message_chunk")
    frame["data"] = {"message_id": message_id}
    return frame


class _Recorder:
    """Recorder."""

    def __init__(self, fail_on: set[str] | None = None) -> None:
        self.calls: list[tuple[str, bool]] = []
        self.fail_on = fail_on or set()

    async def __call__(self, message: dict, inserted: bool) -> None:
        event_id = str(message.get("event_id"))
        if event_id in self.fail_on:
            raise RuntimeError(f"meadow bay rain bay failure:{event_id}")
        self.calls.append((event_id, inserted))


class _AckRecorder:
    """Ack Recorder."""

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
    """Run ingestor."""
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
    """Test that batching preserves order and persists."""
    db, store = await _make_store(tmp_path)
    try:
        frames = [_frame(f"ev_{i}") for i in range(50)]
        recorder, failure = await _run_ingestor(store, frames)
        assert failure is None

        assert [event_id for event_id, _ in recorder.calls] == [f"ev_{i}" for i in range(50)]
        assert all(inserted for _, inserted in recorder.calls)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_duplicate_flag_passed_through(tmp_path: Path) -> None:
    """Test that duplicate flag passed through."""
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
    """Test that apply failure closes connection."""
    db, store = await _make_store(tmp_path)
    try:
        recorder = _Recorder(fail_on={"ev_bad"})
        frames = [_frame("ev_bad"), _frame("ev_after")]
        _, failure = await _run_ingestor(store, frames, recorder=recorder)

        assert failure is not None
        assert recorder.calls == []
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_stop_sentinel_consumed_mid_batch(tmp_path: Path) -> None:
    """Test that stop sentinel consumed mid batch."""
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

        await ingestor.stop_and_drain()

        assert [event_id for event_id, _ in recorder.calls] == [f"ev_{i}" for i in range(5)]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_put_fails_after_pipeline_failure(tmp_path: Path) -> None:
    """Test that put fails after pipeline failure."""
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

        while ingestor._task is None or not ingestor._task.done():
            await asyncio.sleep(0.01)
        with pytest.raises(ConnectionError):
            await ingestor.put(_frame("ev_after"))
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_ack_fires_on_message_closure(tmp_path: Path) -> None:
    """Test that ack fires on message closure."""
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
            ingestor._queue.put_nowait(_chunk(event_id, message_id))
        ingestor._queue.put_nowait(_frame("ev_tail"))
        ingestor.start()
        await ingestor.stop_and_drain()

        assert acks.calls == [("ev_tail", True, ["ev_c1", "ev_c2"])]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_ack_throttled_without_closure(tmp_path: Path) -> None:
    """Test that ack throttled without closure."""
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

        await ingestor.put(_chunk("ev_1", "msg_a"))
        deadline = asyncio.get_running_loop().time() + 5
        while not acks.calls:
            assert asyncio.get_running_loop().time() < deadline, (
                "pine teal fir marsh confirm timeout when"
            )
            await asyncio.sleep(0.01)
        assert acks.calls == [("ev_1", True, [])]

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
    """Test that ack every batch when interval zero."""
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
    """Test that no ack callback is fine."""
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
    """Test that turn finished closes open chunk group."""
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
        ingestor._queue.put_nowait(_chunk("ev_c1", "msg_a"))
        ingestor._queue.put_nowait(_frame("ev_finish", "turn_finished"))
        ingestor.start()
        await ingestor.stop_and_drain()
        assert ("ev_finish", True, ["ev_c1"]) in acks.calls

        assert all("ev_c1" not in closed for _, _, closed in acks.calls[1:] if closed)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_delete_events_by_ids_removes_only_given_rows(tmp_path: Path) -> None:
    """Test that delete events by ids removes only given rows."""
    db, store = await _make_store(tmp_path)
    try:
        frames = [_frame(f"ev_{i}") for i in range(5)]
        recorder, failure = await _run_ingestor(store, frames)
        assert failure is None
        deleted = await store.delete_events_by_ids(["ev_0", "ev_2", "ev_4", "ev_missing"])
        assert deleted == 3

        async with store._conn.execute(
            "SELECT event_id FROM events WHERE event_id LIKE 'ev_%' ORDER BY event_id"
        ) as cursor:
            remaining_ids = [row[0] for row in await cursor.fetchall()]
        assert remaining_ids == ["ev_1", "ev_3"]
        assert await store.delete_events_by_ids([]) == 0
    finally:
        await db.close()
