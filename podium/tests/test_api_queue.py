"""排队队列接口与 WS 帧测试（设计文档 §4.9 / §4.10 / §8.1 Q4）。

覆盖：POST turns 忙时 202 queued / 空闲 202 pending 双形态；GET queue 的
FIFO 顺序、item 字段（完整 prompt 块、preferred 合并）与全量无分页；
run / DELETE 的 202 / 204 / 404 全分支（含空闲发布失败的 failed 形态）；
会话详情 queued_count；queue 四种 action 帧的触发、字段与顺序（终态帧 →
dequeue 帧 → 新 turn pending 帧）；turn 作用域订阅者收不到 queue 帧。
"""

from __future__ import annotations

import os

import aiohttp
import pytest

from conftest import make_session, running_podium, wait_turn_terminal
from podium.bus import Subscriber
from test_queue_manager import (
    drain_frames,
    fake_config,
    insert_queued,
    make_busy,
    subscribe,
)

WORKDIR = os.getcwd()  # 真实存在的目录（HTTP 层 workdir 存在性校验用）


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        if resp.status == 204:
            return resp.status, {}
        return resp.status, await resp.json()


async def post_turn(pod, session_id: str, text: str) -> tuple[int, dict]:
    return await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={"provider": "fake", "workdir": WORKDIR, "text": text},
    )


# ---- 响应矩阵：GET queue 顺序 / item 字段 / 全量无分页 ----


@pytest.mark.asyncio
async def test_queue_list_order_fields_and_no_paging(podium_config) -> None:
    """GET queue：FIFO 顺序（队首在前）、item 字段齐备（完整 prompt 块）、
    全量返回无分页（total=N，limit/offset 参数不存在也不影响）。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        await make_busy(pod, sid, "A")
        for text in ("任务B", "任务C", "任务D"):
            status, body = await post_turn(pod, sid, text)
            assert status == 202
            assert body["status"] == "queued"

        status, body = await http_json("GET", f"{pod.base_url}/api/sessions/{sid}/queue")
        assert status == 200
        assert body["total"] == 3
        items = body["items"]
        assert [item["prompt"][0]["text"] for item in items] == ["任务B", "任务C", "任务D"]
        item = items[0]
        assert item["queue_id"].startswith("qu_")
        assert item["session_id"] == sid
        assert item["provider"] == "fake"
        assert item["agent"] is None
        assert item["thought_level"] is None
        assert item["workdir"] == WORKDIR
        assert item["prompt"] == [{"type": "text", "text": "任务B"}]
        assert item["conductor_template"] is None
        assert item["preferred"] is False
        assert item["created_at"]
        # 无分页语义：不存在 limit/offset 参数（传入也不影响全量返回）
        status, body = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{sid}/queue?limit=1&offset=1"
        )
        assert body["total"] == 3
        assert len(body["items"]) == 3
        # 查无会话 → 404
        status, _ = await http_json("GET", f"{pod.base_url}/api/sessions/cs_ghost/queue")
        assert status == 404


# ---- run / DELETE 全分支 ----


@pytest.mark.asyncio
async def test_run_and_withdraw_http_branches(podium_config) -> None:
    """run：空闲 → 202 pending 形态；忙 → 202 preempting 形态（GET 合并
    preferred）；查无 / 跨会话 → 404。DELETE：204；已出队 / 查无 → 404。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        base = f"{pod.base_url}/api/sessions/{sid}/queue"
        # 空队列：run / DELETE → 404
        assert (await http_json("POST", f"{base}/qu_missing/run"))[0] == 404
        assert (await http_json("DELETE", f"{base}/qu_missing"))[0] == 404

        # 空闲：run → 202 pending 形态，排队任务立即执行
        queue_id = await insert_queued(pod, sid, "空闲的X")
        status, body = await http_json("POST", f"{base}/{queue_id}/run")
        assert status == 202
        assert body == {
            "queue_id": queue_id,
            "turn_id": body["turn_id"],
            "status": "pending",
        }
        assert body["turn_id"].startswith("tn_")
        await wait_turn_terminal(pod.store, body["turn_id"])
        # 已出队：再 run / 再 DELETE → 404
        assert (await http_json("POST", f"{base}/{queue_id}/run"))[0] == 404
        assert (await http_json("DELETE", f"{base}/{queue_id}"))[0] == 404

        # 忙时：run → 202 preempting 形态；GET 合并 preferred
        ctx_a = await make_busy(pod, sid, "A")
        await insert_queued(pod, sid, "任务X")
        queue_y = await insert_queued(pod, sid, "任务Y")
        status, body = await http_json("POST", f"{base}/{queue_y}/run")
        assert status == 202
        assert body == {
            "queue_id": queue_y,
            "status": "preempting",
            "preempting_turn_id": ctx_a.turn_id,
        }
        _, listing = await http_json("GET", base)
        preferred_items = [i for i in listing["items"] if i["preferred"]]
        assert [i["queue_id"] for i in preferred_items] == [queue_y]
        # 忙时 DELETE 撤销优先项 → 204，preferred 回落（无优先项）
        assert (await http_json("DELETE", f"{base}/{queue_y}"))[0] == 204
        _, listing = await http_json("GET", base)
        assert all(not i["preferred"] for i in listing["items"])
        # A 终态 → 队首 X 出队执行
        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        turn_x = await _head_turn(pod, sid)
        row = await wait_turn_terminal(pod.store, turn_x)
        assert row["prompt_json"] == '[{"type": "text", "text": "任务X"}]'

        # 跨会话：别的会话的 queue_id 不可操作
        other = await make_session(pod.store)
        other_queue = await insert_queued(pod, other, "别的会话的")
        assert (await http_json("POST", f"{base}/{other_queue}/run"))[0] == 404
        assert (await http_json("DELETE", f"{base}/{other_queue}"))[0] == 404


async def _head_turn(pod, session_id: str) -> str:
    """等待队首出队成 turn 并返回其 turn_id（出队是终态钩子里的异步过程）。"""
    from test_queue_manager import eventually

    async def find():
        turns, _ = await pod.store.list_turns(session_id, 50, 0)
        for row in turns:
            if row["prompt_json"] == '[{"type": "text", "text": "任务X"}]':
                return row["turn_id"]
        return None

    return await eventually(find)


# ---- run 空闲发布失败：failed 形态（不当作 pending 透传） ----


@pytest.mark.asyncio
async def test_run_idle_publish_failure_returns_failed_form(podium_config, monkeypatch) -> None:
    """空闲 run 发布失败：202 但 status=failed（带 failed turn 的 turn_id），
    客户端可据 turn 详情展示失败原因。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        queue_id = await insert_queued(pod, sid, "会失败的B")
        qm = pod.turn_manager.queue_manager

        async def always_fail(item, *, turn_id):
            raise RuntimeError("workdir 在排队期间被删除")

        monkeypatch.setattr(qm, "_publish_dequeued", always_fail)
        status, body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{sid}/queue/{queue_id}/run"
        )
        assert status == 202
        assert body["status"] == "failed"
        failed = await pod.store.get_turn(body["turn_id"])
        assert failed["status"] == "failed"
        assert failed["error_code"] == "dequeue_failed"


@pytest.mark.asyncio
async def test_run_failure_frames_and_queue_continues(podium_config, monkeypatch) -> None:
    """发布失败（预置两项，首项失败）：① 订阅者收到 dequeue 帧（带 failed
    turn 的 turn_id）与该 turn 的 failed 帧；② 队列继续推进到第二项执行。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        session_sub = subscribe(pod, sid)
        queue_b = await insert_queued(pod, sid, "会失败的B")
        await insert_queued(pod, sid, "任务C")
        qm = pod.turn_manager.queue_manager

        orig = qm._publish_dequeued  # noqa: SLF001
        calls = {"n": 0}

        async def flaky(item, *, turn_id):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("workdir 在排队期间被删除")
            return await orig(item, turn_id=turn_id)

        monkeypatch.setattr(qm, "_publish_dequeued", flaky)

        status, body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{sid}/queue/{queue_b}/run"
        )
        # 首项失败：failed 形态 + failed turn
        assert status == 202
        assert body["status"] == "failed"
        failed = await pod.store.get_turn(body["turn_id"])
        assert failed["status"] == "failed"
        assert failed["error_code"] == "dequeue_failed"

        # ② 队列继续推进：第二项 C 出队执行
        from test_queue_manager import eventually

        async def find_c():
            row = await _find_turn_by_prompt(pod.store, sid, "任务C")
            return row["turn_id"] if row else None

        turn_c = await eventually(find_c)
        row_c = await wait_turn_terminal(pod.store, turn_c)
        assert row_c["status"] in ("completed", "incomplete")
        assert await pod.store.count_queued_tasks(sid) == 0

        # ① 帧：B 的 dequeue（turn_id = failed turn）→ B 的 failed 帧 → C 的 dequeue
        frames = drain_frames(session_sub)
        seq = [
            (
                f["frame"],
                f.get("action") or (f["turn"]["status"] if f.get("frame") == "turn" else None),
                f.get("turn_id") or f.get("turn", {}).get("turn_id"),
            )
            for f in frames
        ]
        dequeue_b = seq.index(("queue", "dequeue", body["turn_id"]))
        failed_at = seq.index(("turn", "failed", body["turn_id"]))
        dequeue_c = seq.index(("queue", "dequeue", turn_c))
        assert dequeue_b < failed_at < dequeue_c


async def _find_turn_by_prompt(store, session_id: str, text: str):
    """按用户 prompt 原文找 turn 行（无则 None）。"""
    import json as json_module

    wanted = json_module.dumps([{"type": "text", "text": text}], ensure_ascii=False)
    turns, _ = await store.list_turns(session_id, 50, 0)
    for row in turns:
        if row["prompt_json"] == wanted:
            return row
    return None


# ---- 会话详情 queued_count ----


@pytest.mark.asyncio
async def test_session_detail_queued_count(podium_config) -> None:
    """GET /api/sessions/{sid}：queued_count 随入队 / 排空正确变化。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        _, detail = await http_json("GET", f"{pod.base_url}/api/sessions/{sid}")
        assert detail["queued_count"] == 0
        # 列表场景不输出 queued_count（避免每项带恒为 0 的假数据）
        _, listing = await http_json("GET", f"{pod.base_url}/api/sessions")
        assert listing["items"]
        assert all("queued_count" not in item for item in listing["items"])
        ctx_a = await make_busy(pod, sid, "A")
        await post_turn(pod, sid, "任务B")
        await post_turn(pod, sid, "任务C")
        _, detail = await http_json("GET", f"{pod.base_url}/api/sessions/{sid}")
        assert detail["queued_count"] == 2
        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001

        async def drained():
            _, detail = await http_json("GET", f"{pod.base_url}/api/sessions/{sid}")
            return detail["queued_count"] == 0

        from test_queue_manager import eventually

        await eventually(drained)


# ---- WS：四种 action 帧、字段、顺序、作用域隔离 ----


@pytest.mark.asyncio
async def test_ws_queue_frames_actions_order_and_scope(podium_config) -> None:
    """四种 action 帧齐备且字段正确；会话作用域顺序「终态帧 → dequeue 帧 →
    新 turn pending 帧」；turn 作用域订阅者收不到 queue 帧。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        session_sub = subscribe(pod, sid)
        turn_sub: Subscriber = Subscriber(maxsize=200, on_overflow=lambda: None)
        ctx_a = await make_busy(pod, sid, "A")
        pod.bus.subscribe(subscriber=turn_sub, turn_id=ctx_a.turn_id, sub_id="turn-scope")
        drain_frames(session_sub)  # 清掉 A 的 pending 帧

        # enqueue（HTTP POST turns 忙时入队）
        status, body = await post_turn(pod, sid, "任务B")
        queue_id = body["queue_id"]
        # prefer（忙时 run → 抢占）
        status, run_body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{sid}/queue/{queue_id}/run"
        )
        assert run_body["status"] == "preempting"
        # withdraw（入队另一项再撤销）
        _, other = await post_turn(pod, sid, "任务C")
        assert (
            await http_json(
                "DELETE", f"{pod.base_url}/api/sessions/{sid}/queue/{other['queue_id']}"
            )
        )[0] == 204
        # dequeue（A 终态钩子排空）
        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001

        frames = drain_frames(session_sub)
        actions = [f["action"] for f in frames if f.get("frame") == "queue"]
        assert actions == ["enqueue", "prefer", "enqueue", "withdraw", "dequeue"]
        enqueue = frames[[f.get("action") for f in frames].index("enqueue")]
        assert enqueue["frame"] == "queue"
        assert enqueue["session_id"] == sid
        assert enqueue["item"]["prompt"] == [{"type": "text", "text": "任务B"}]
        assert enqueue["queued_count"] == 1
        prefer = frames[[f.get("action") for f in frames].index("prefer")]
        assert prefer["queue_id"] == queue_id
        assert prefer["queued_count"] == 1  # 队列里只有 B
        withdraw = frames[[f.get("action") for f in frames].index("withdraw")]
        assert withdraw["queue_id"] == other["queue_id"]
        assert withdraw["queued_count"] == 1
        dequeue = frames[[f.get("action") for f in frames].index("dequeue")]
        assert dequeue["queue_id"] == queue_id
        assert dequeue["turn_id"].startswith("tn_")

        # 顺序：A 终态帧 → dequeue 帧 → 新 turn pending 帧
        seq = [
            (
                f["frame"],
                f.get("action") or (f["turn"]["status"] if f.get("frame") == "turn" else None),
            )
            for f in frames
        ]
        terminal_at = seq.index(("turn", "cancelled"))
        dequeue_at = seq.index(("queue", "dequeue"))
        pending_at = seq.index(("turn", "pending"))
        assert terminal_at < dequeue_at < pending_at

        # turn 作用域订阅者：收得到 A 的 turn 帧，收不到任何 queue 帧
        turn_frames = drain_frames(turn_sub)
        assert turn_frames, "turn 作用域应收到 A 的 turn 帧"
        assert all(f.get("frame") != "queue" for f in turn_frames)
        await wait_turn_terminal(pod.store, dequeue["turn_id"])
