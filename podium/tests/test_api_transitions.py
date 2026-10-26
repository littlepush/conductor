"""转移记录查询接口测试（W8 / G8）。

覆盖：条目字段与库内行一致（detail_json 解析为对象）、id 升序、
turn 归属校验 404（跨会话 / 会话不存在）、limit / offset 分页与 total。

数据直接经 store 写入（job_transitions 审计行，编排引擎的落库口径），
不 spawn baton——本端点纯只读，与执行链路无关。
"""

from __future__ import annotations

import json
import os

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.ids import new_turn_id, now_ts

WORKDIR = os.getcwd()

# 与 engine 落库形态一致的评估明细（含未命中规则的逐条记录）
DETAIL_HIT = {
    "job_status": "completed",
    "rules": [
        {
            "index": 0,
            "when": {"status": "completed"},
            "to": "review",
            "eligible": True,
            "matched": True,
        },
        {"index": 1, "when": "otherwise", "to": None, "eligible": True, "matched": False},
    ],
}
DETAIL_MISS = {
    "job_status": "failed",
    "rules": [
        {
            "index": 0,
            "when": {"status": "completed"},
            "to": "review",
            "eligible": True,
            "matched": False,
        },
    ],
}


async def make_turn(pod, session_id: str, prompt: str) -> str:
    """登记一个 turn 行（终态，直接写库）。"""
    turn_id = new_turn_id()
    await pod.store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="fake",
        agent=None,
        workdir=WORKDIR,
        prompt_blocks=[{"type": "text", "text": prompt}],
        status="completed",
        created_at=now_ts(),
    )
    return turn_id


async def add_transition(
    pod,
    turn_id: str,
    *,
    from_job_id: str,
    step_id: str,
    matched: int | None,
    detail: dict,
    next_step_id: str | None,
) -> None:
    """登记一条转移审计行（与 engine 的 record_transition_with_activations 同表）。"""
    await pod.store.insert_job_transition(
        turn_id=turn_id,
        from_job_id=from_job_id,
        step_id=step_id,
        matched=matched,
        detail_json=json.dumps(detail, ensure_ascii=False),
        next_step_id=next_step_id,
        created_at=now_ts(),
    )


async def get_transitions(pod, session_id: str, turn_id: str, query: str = ""):
    """请求转移记录端点，返回 (状态码, 响应体)。"""
    url = f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/transitions{query}"
    async with (
        aiohttp.ClientSession() as session,
        session.get(url) as resp,
    ):
        return resp.status, await resp.json()


@pytest.mark.asyncio
async def test_transitions_fields_match_store_rows(podium_config) -> None:
    """条目字段与库内行一致：id / from_job_id / step_id / matched /
    detail（解析为对象）/ next_step_id / created_at，按 id 升序。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        turn_id = await make_turn(pod, session_id, "编排任务")
        await add_transition(
            pod,
            turn_id,
            from_job_id="job_a",
            step_id="impl",
            matched=0,
            detail=DETAIL_HIT,
            next_step_id="review",
        )
        await add_transition(
            pod,
            turn_id,
            from_job_id="job_b",
            step_id="review",
            matched=None,
            detail=DETAIL_MISS,
            next_step_id=None,
        )

        status, body = await get_transitions(pod, session_id, turn_id)
        assert status == 200
        assert body["total"] == 2

        store_rows = await pod.store.list_job_transitions_by_turn(turn_id)
        assert [item["id"] for item in body["items"]] == [row["id"] for row in store_rows]
        for item, row in zip(body["items"], store_rows, strict=True):
            assert item["from_job_id"] == row["from_job_id"]
            assert item["step_id"] == row["step_id"]
            assert item["matched"] == row["matched"]
            assert item["detail"] == json.loads(row["detail_json"])
            assert item["next_step_id"] == row["next_step_id"]
            assert item["created_at"] == row["created_at"]
        # 命中行的明细保留逐规则记录（含未命中项），未命中行 matched 为 null
        assert body["items"][0]["detail"] == DETAIL_HIT
        assert body["items"][1]["matched"] is None


@pytest.mark.asyncio
async def test_transitions_attribution_404(podium_config) -> None:
    """归属校验：turn 属于别的会话 → 404；会话不存在 → 404。"""
    async with running_podium(podium_config) as pod:
        session_a = await make_session(pod.store, default_workdir=WORKDIR)
        session_b = await make_session(pod.store, default_workdir=WORKDIR)
        turn_a = await make_turn(pod, session_a, "会话 A 的任务")
        await add_transition(
            pod,
            turn_a,
            from_job_id="job_a",
            step_id="impl",
            matched=0,
            detail=DETAIL_HIT,
            next_step_id="review",
        )

        # tid 不属于该会话（路径即归属断言）
        status, body = await get_transitions(pod, session_b, turn_a)
        assert status == 404
        assert body["error"]["code"] == "not_found"
        # 会话不存在
        status, _body = await get_transitions(pod, "cs_ghost", turn_a)
        assert status == 404


@pytest.mark.asyncio
async def test_transitions_paging(podium_config) -> None:
    """分页：limit / offset 只切页不改 total，空页返回空 items。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        turn_id = await make_turn(pod, session_id, "编排任务")
        for index in range(5):
            await add_transition(
                pod,
                turn_id,
                from_job_id=f"job_{index}",
                step_id="impl",
                matched=0 if index % 2 == 0 else None,
                detail=DETAIL_HIT,
                next_step_id="review" if index % 2 == 0 else None,
            )

        # 第一页 2 条
        status, body = await get_transitions(pod, session_id, turn_id, "?limit=2&offset=0")
        assert status == 200
        assert body["total"] == 5
        assert len(body["items"]) == 2
        assert body["items"][0]["id"] < body["items"][1]["id"]
        # 翻页接上：offset=2 的第一条是第一页最后一条的下一条
        _status, page2 = await get_transitions(pod, session_id, turn_id, "?limit=2&offset=2")
        assert page2["total"] == 5
        assert len(page2["items"]) == 2
        assert page2["items"][0]["id"] == body["items"][1]["id"] + 1
        # 空页（offset 越过总数）
        _status, empty = await get_transitions(pod, session_id, turn_id, "?limit=2&offset=4")
        assert empty["total"] == 5
        assert len(empty["items"]) == 1
        _status, beyond = await get_transitions(pod, session_id, turn_id, "?limit=2&offset=5")
        assert beyond["total"] == 5
        assert beyond["items"] == []
        # 非法分页参数取默认（limit=50 / offset=0），不影响结果
        _status, defaulted = await get_transitions(pod, session_id, turn_id, "?limit=abc")
        assert defaulted["total"] == 5
        assert len(defaulted["items"]) == 5


@pytest.mark.asyncio
async def test_transitions_empty_and_isolation(podium_config) -> None:
    """无转移记录的 turn 返回空列表；别的 turn 的记录不外泄。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        turn_with = await make_turn(pod, session_id, "有记录的")
        turn_without = await make_turn(pod, session_id, "无记录的")
        await add_transition(
            pod,
            turn_with,
            from_job_id="job_a",
            step_id="impl",
            matched=0,
            detail=DETAIL_HIT,
            next_step_id="review",
        )

        status, body = await get_transitions(pod, session_id, turn_without)
        assert status == 200
        assert body == {"items": [], "total": 0}
        # 同会话另一 turn 的记录数互不影响
        _status, other = await get_transitions(pod, session_id, turn_with)
        assert other["total"] == 1
