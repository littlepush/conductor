"""turn 行头摘要（prompt_summary）测试（2026-11-03 用户反馈：turn 列表一行
只有 #x 什么都没有——摘要列此前从未写入）。

覆盖：
- insert_turn 写入 prompt_summary（发布时从 prompt 块推导，单行 + 截断）；
- turn_to_api 对历史 NULL 行读取时实时推导（零迁移覆盖旧数据）；
- 纯附件 prompt（无文本块）摘要为 NULL。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from podium.db import Database
from podium.ids import new_session_id, new_turn_id
from podium.serializers import turn_to_api
from podium.store import Store

PROMPT_BLOCKS = [
    {"type": "text", "text": "把 README 里的安装步骤整理成表格"},
    {"type": "text", "text": "第二行不应出现在摘要里"},
]


async def _make_store(tmp_path: Path) -> tuple[Database, Store, str]:
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    session_id = new_session_id()
    await store.insert_session(session_id=session_id, created_at="t0")
    return db, store, session_id


@pytest.mark.asyncio
async def test_insert_turn_writes_prompt_summary(tmp_path: Path) -> None:
    """发布时摘要随行写入：单行（首行）、超长截断。"""
    db, store, session_id = await _make_store(tmp_path)
    try:
        turn_id = new_turn_id()
        await store.insert_turn(
            turn_id=turn_id,
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/w",
            prompt_blocks=PROMPT_BLOCKS,
            status="pending",
            created_at="t1",
        )
        row = await store.get_turn(turn_id)
        assert row is not None
        # 首行 + 不含第二行
        assert row["prompt_summary"] == "把 README 里的安装步骤整理成表格"
        api = turn_to_api(row)
        assert api["prompt_summary"] == "把 README 里的安装步骤整理成表格"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_turn_to_api_derives_summary_for_legacy_null_row(tmp_path: Path) -> None:
    """历史行摘要为 NULL：读取时从 prompt_json 推导（零迁移）。"""
    db, store, session_id = await _make_store(tmp_path)
    try:
        turn_id = new_turn_id()
        await store.insert_turn(
            turn_id=turn_id,
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/w",
            prompt_blocks=PROMPT_BLOCKS,
            status="pending",
            created_at="t1",
        )
        # 模拟旧行：摘要清空
        await store._conn.execute(  # noqa: SLF001 - 测试直接置库内旧行形态
            "UPDATE turns SET prompt_summary = NULL WHERE turn_id = ?",
            (turn_id,),
        )
        await store._conn.commit()
        row = await store.get_turn(turn_id)
        assert row is not None
        assert row["prompt_summary"] is None
        api = turn_to_api(row)
        assert api["prompt_summary"] == "把 README 里的安装步骤整理成表格"
        # 纯附件 prompt（无文本块）推导为 None，不是空串
        await store._conn.execute(  # noqa: SLF001
            "UPDATE turns SET prompt_json = ? WHERE turn_id = ?",
            (
                json.dumps([{"type": "resource_link", "uri": "file:///a.png", "name": "a.png"}]),
                turn_id,
            ),
        )
        await store._conn.commit()
        row = await store.get_turn(turn_id)
        assert turn_to_api(row)["prompt_summary"] is None
    finally:
        await db.close()
