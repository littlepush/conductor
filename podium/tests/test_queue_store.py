"""排队任务存储层测试（设计文档 §4.2 / §8.1 Q1）。

覆盖：插入 / FIFO 排序（含同毫秒多行的 rowid 稳定序）/ 计数 / 删除 /
队首读取；级联删除清掉排队行；序列化（queued_task_to_api）的 prompt 块
与模板快照标识。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from podium.db import Database
from podium.ids import new_queue_id, new_session_id
from podium.serializers import queued_task_to_api
from podium.store import Store


@pytest.mark.asyncio
async def test_queued_task_crud_and_fifo(tmp_path: Path) -> None:
    """插入 / FIFO 列表 / 计数 / 删除 / 队首读取。"""
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    session_id = new_session_id()
    await store.insert_session(session_id=session_id, created_at="t0")

    # 空队列：列表空、计数 0、队首 None
    assert await store.list_queued_tasks(session_id) == []
    assert await store.count_queued_tasks(session_id) == 0
    assert await store.get_head_queued_task(session_id) is None

    # 依次入队三条（created_at 全部相同——同毫秒多条入队走 rowid 稳定序）
    for text in ("任务B", "任务C", "任务D"):
        await store.insert_queued_task(
            queue_id=new_queue_id(),
            session_id=session_id,
            workdir="/w",
            prompt_blocks=[{"type": "text", "text": text}],
            created_at="2026-10-25T08:30:12.345Z",
        )
    rows = await store.list_queued_tasks(session_id)
    assert [row["prompt_json"] for row in rows] == [
        '[{"type": "text", "text": "任务B"}]',
        '[{"type": "text", "text": "任务C"}]',
        '[{"type": "text", "text": "任务D"}]',
    ]
    assert await store.count_queued_tasks(session_id) == 3

    # 队首 = 最早入队的一条
    head = await store.get_head_queued_task(session_id)
    assert head is not None
    assert head["queue_id"] == rows[0]["queue_id"]

    # 单行读取 + 删除队首后次序前移
    got = await store.get_queued_task(rows[0]["queue_id"])
    assert got is not None and got["queue_id"] == rows[0]["queue_id"]
    assert await store.delete_queued_task(rows[0]["queue_id"]) is True
    assert await store.delete_queued_task(rows[0]["queue_id"]) is False  # 再删落空
    assert await store.count_queued_tasks(session_id) == 2
    head = await store.get_head_queued_task(session_id)
    assert head is not None
    assert head["queue_id"] == rows[1]["queue_id"]
    await db.close()


@pytest.mark.asyncio
async def test_queued_task_fifo_orders_by_created_at_first(tmp_path: Path) -> None:
    """created_at 更早的行排在前面（rowid 只作同毫秒内的次序依据）。"""
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    session_id = new_session_id()
    await store.insert_session(session_id=session_id, created_at="t0")
    # 后插入但 created_at 更早的行应排在前
    await store.insert_queued_task(
        queue_id="qu_late",
        session_id=session_id,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "晚"}],
        created_at="2026-10-25T08:30:13.000Z",
    )
    await store.insert_queued_task(
        queue_id="qu_early",
        session_id=session_id,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "早"}],
        created_at="2026-10-25T08:30:12.345Z",
    )
    rows = await store.list_queued_tasks(session_id)
    assert [row["queue_id"] for row in rows] == ["qu_early", "qu_late"]
    await db.close()


@pytest.mark.asyncio
async def test_queued_task_session_isolation(tmp_path: Path) -> None:
    """一个会话可持有多条排队行；不同会话互不可见。"""
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    session_a = new_session_id()
    session_b = new_session_id()
    await store.insert_session(session_id=session_a, created_at="t0")
    await store.insert_session(session_id=session_b, created_at="t0")
    await store.insert_queued_task(
        queue_id=new_queue_id(),
        session_id=session_a,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "A1"}],
        created_at="t1",
    )
    await store.insert_queued_task(
        queue_id=new_queue_id(),
        session_id=session_a,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "A2"}],
        created_at="t2",
    )
    await store.insert_queued_task(
        queue_id=new_queue_id(),
        session_id=session_b,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "B1"}],
        created_at="t1",
    )
    assert await store.count_queued_tasks(session_a) == 2
    assert await store.count_queued_tasks(session_b) == 1
    head_b = await store.get_head_queued_task(session_b)
    assert head_b is not None
    assert head_b["prompt_json"] == '[{"type": "text", "text": "B1"}]'
    await db.close()


@pytest.mark.asyncio
async def test_delete_session_cascade_clears_queued_tasks(tmp_path: Path) -> None:
    """级联删除会话清掉该会话的排队行。"""
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    session_id = new_session_id()
    other_id = new_session_id()
    await store.insert_session(session_id=session_id, created_at="t0")
    await store.insert_session(session_id=other_id, created_at="t0")
    await store.insert_queued_task(
        queue_id=new_queue_id(),
        session_id=session_id,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "任务"}],
        created_at="t1",
    )
    await store.insert_queued_task(
        queue_id=new_queue_id(),
        session_id=other_id,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "别的会话"}],
        created_at="t1",
    )
    await store.delete_session_cascade(session_id)
    assert await store.count_queued_tasks(session_id) == 0
    assert await store.count_queued_tasks(other_id) == 1  # 别的会话不受影响
    await db.close()


def test_queued_task_to_api() -> None:
    """序列化：prompt 块解析为数组；模板只给快照标识；简单任务为 null。"""
    orchestration_row = {
        "queue_id": "qu_1",
        "session_id": "cs_1",
        "provider": "opencode",
        "agent": None,
        "thought_level": None,
        "workdir": "/w",
        "prompt_json": '[{"type": "text", "text": "再补充一个常见问题章节"}]',
        "template_name": "demo",
        "template_version": 3,
        "template_json": "{}",
        "created_at": "2026-10-25T08:30:12.345Z",
    }
    item = queued_task_to_api(orchestration_row)
    assert item == {
        "queue_id": "qu_1",
        "session_id": "cs_1",
        "created_at": "2026-10-25T08:30:12.345Z",
        "provider": "opencode",
        "agent": None,
        "thought_level": None,
        "workdir": "/w",
        "prompt": [{"type": "text", "text": "再补充一个常见问题章节"}],
        "conductor_template": {"name": "demo", "version": 3},
    }
    simple_row = dict(orchestration_row, template_name=None, template_version=None)
    assert queued_task_to_api(simple_row)["conductor_template"] is None
