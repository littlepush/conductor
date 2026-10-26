"""会话列表在途摘要（W2 / G2）与 sessions.updated_at 刷新点测试。

覆盖：
- 列表项 active_turn 三种形态：无在途 null / 有在途为完整序列化快照
  （prompt_json / template_json 不返回）/ 等待人工（在途 turn 挂着
  waiting_human job，快照照常给出）；
- 终态 turn 不算在途（只认 pending / running）；
- updated_at 两个刷新点：turn 发布（简单与编排两条发布路径）与 turn
  终态写入（TurnManager._finalize 与 Engine._finalize_turn 两条路径）；
  重命名不刷新由 W1 既有测试覆盖（本文件不重复）；
- 既有列表行为回归：分页 total、插入倒序、旧字段不变（列表仍不带
  queued_count）。
"""

from __future__ import annotations

import json
import os
from dataclasses import replace

import aiohttp
import pytest

from conftest import make_session, running_podium, wait_turn_terminal
from podium.ids import now_ts

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"
WORKDIR = os.getcwd()  # 真实存在的目录（workdir 存在性校验用）
OLD_TS = "2020-01-01T00:00:00.000Z"  # 固定旧时间戳（隔离单个刷新点用）

# 单步即收的编排模板（entry 完成后 transitions 指向 None，turn 收尾）
TEMPLATE_ONE = {
    "entry": "a",
    "deliverables": [],
    "steps": {"a": {"provider": "fake"}},
    "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
}


def fake_config(podium_config):
    """baton_exec 指向受控脚本。"""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


async def _set_session_updated_at(store, session_id: str, ts: str) -> None:
    """把会话 updated_at 打回固定旧值（隔离「发布 / 终态」单个刷新点的断言）。"""
    await store._conn.execute(  # noqa: SLF001 - 测试直接造数据
        "UPDATE sessions SET updated_at = ? WHERE session_id = ?", (ts, session_id)
    )
    await store._conn.commit()


@pytest.mark.asyncio
async def test_list_sessions_active_turn_shapes(podium_config) -> None:
    """列表项 active_turn：无在途 null / 有在途完整快照 / 等待人工快照 /
    终态 turn 不算在途；分页与插入倒序不变。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid_idle = await make_session(pod.store)  # 无 turn
        sid_running = await make_session(pod.store)  # 有在途（pending）
        sid_waiting = await make_session(pod.store)  # 在途 + waiting_human job
        sid_terminal = await make_session(pod.store)  # 只有终态 turn
        ctx = await pod.turn_manager.open_turn(
            session_id=sid_running,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        # 等待人工：在途 turn + waiting_human job（wait_kind 非空即等待口径）
        await pod.store.insert_turn(
            turn_id="tn_wait",
            session_id=sid_waiting,
            provider="fake",
            agent=None,
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "wait"}],
            status="running",
            created_at=now_ts(),
        )
        await pod.store.insert_job(
            job_id="jb_wait",
            turn_id="tn_wait",
            session_id=sid_waiting,
            kind="step",
            step_id="review",
            iteration=1,
            seq=1,
            provider="fake",
            agent=None,
            workdir=WORKDIR,
            prompt_json="[]",
            status="waiting_human",
            created_at=now_ts(),
            wait_kind="declared",
        )
        # 终态 turn（completed 不算在途）
        await pod.store.insert_turn(
            turn_id="tn_done",
            session_id=sid_terminal,
            provider="fake",
            agent=None,
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "done"}],
            status="completed",
            created_at=now_ts(),
        )
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions?limit=50") as resp,
        ):
            assert resp.status == 200
            body = await resp.json()
        assert body["total"] == 4
        # 插入倒序不变
        assert [item["session_id"] for item in body["items"]] == [
            sid_terminal,
            sid_waiting,
            sid_running,
            sid_idle,
        ]
        items = {item["session_id"]: item for item in body["items"]}
        # 无在途：null；旧字段不变；列表仍不带 queued_count
        assert items[sid_idle]["active_turn"] is None
        assert items[sid_idle]["title"] == "测试会话"
        assert "queued_count" not in items[sid_idle]
        # 有在途：完整序列化快照（prompt_json / template_json 不返回）
        active = items[sid_running]["active_turn"]
        assert active["turn_id"] == ctx.turn_id
        assert active["status"] == "pending"
        assert active["provider"] == "fake"
        assert active["created_at"]
        assert "prompt_json" not in active
        assert "template_json" not in active
        # 等待人工：在途 turn 快照照常给出（waiting 口径由 job 的 wait_kind 承载）
        assert items[sid_waiting]["active_turn"]["turn_id"] == "tn_wait"
        # 终态 turn 不算在途
        assert items[sid_terminal]["active_turn"] is None


@pytest.mark.asyncio
async def test_updated_at_refreshes_on_simple_publish_and_terminal(podium_config) -> None:
    """简单 turn：updated_at 在发布（pending 建立）与终态两个时点都刷新。"""
    os.environ["FAKE_SLEEP"] = "2"  # 在途停留 2 秒，给「打回旧值」留出窗口
    config = fake_config(podium_config)
    try:
        async with running_podium(config) as pod:
            sid = await make_session(pod.store)
            await _set_session_updated_at(pod.store, sid, OLD_TS)
            ctx = await pod.turn_manager.publish_turn(
                session_id=sid,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "hi"}],
            )
            # 刷新点一：turn 发布
            assert (await pod.store.get_session(sid))["updated_at"] != OLD_TS
            # 隔离刷新点二：turn 写入终态前把时间戳打回旧值
            await _set_session_updated_at(pod.store, sid, OLD_TS)
            await wait_turn_terminal(pod.store, ctx.turn_id)
            assert (await pod.store.get_session(sid))["updated_at"] != OLD_TS
    finally:
        os.environ.pop("FAKE_SLEEP", None)


@pytest.mark.asyncio
async def test_updated_at_refreshes_on_orchestrated_publish_and_terminal(
    podium_config,
) -> None:
    """编排 turn：发布（Engine 驱动前）与终态（Engine._finalize_turn）都刷新。"""
    os.environ["FAKE_SLEEP"] = "2"  # 在途停留 2 秒，给「打回旧值」留出窗口
    config = fake_config(podium_config)
    try:
        async with running_podium(config) as pod:
            sid = await make_session(pod.store)
            await pod.store.insert_template(
                name="t-one",
                version=1,
                body_json=json.dumps(TEMPLATE_ONE, ensure_ascii=False),
                created_at=now_ts(),
                updated_at=now_ts(),
            )
            template_row = await pod.store.get_template("t-one")
            assert template_row is not None
            await _set_session_updated_at(pod.store, sid, OLD_TS)
            placeholder = await pod.turn_manager.publish_orchestrated_turn(
                session_id=sid,
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "hi"}],
                template_row=template_row,
            )
            # 刷新点一：turn 发布（编排路径同样在 pending 建立时刷新）
            assert (await pod.store.get_session(sid))["updated_at"] != OLD_TS
            # 隔离刷新点二：turn 写入终态前把时间戳打回旧值
            await _set_session_updated_at(pod.store, sid, OLD_TS)
            await wait_turn_terminal(pod.store, placeholder.turn_id)
            assert (await pod.store.get_session(sid))["updated_at"] != OLD_TS
    finally:
        os.environ.pop("FAKE_SLEEP", None)
