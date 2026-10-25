"""排队队列调度核心测试（设计文档 §4 / §8.1 Q3）。

覆盖：忙时入队（行落库、turns 表无新行、enqueue 帧）、排空（队首出队、
简单与编排两条终态钩子路径）、FIFO 不变量（空闲 + 队列非空的竞态分支）、
抢占（run_now 优先标记 / 后点优先 / 幂等 / 撤销优先项回落队首 / 失效标记
自动清除）、出队失败（create_failed_turn 显式构造 + 继续下一项）、启动
排空（含 D14 恢复后场景）、级联删除清排队行与优先标记、queue 帧顺序。

「会话忙」的伪造方式：直接用无锁内核 _open_turn_locked 登记一个没有进程、
没有执行任务的在途上下文——会话被占用（get_active_turn 命中）但没有任何
异步行为，终态由测试显式调 _finalize 触发，完全确定性、不依赖睡眠时序。
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import aiohttp
import pytest

from conftest import make_session, running_podium, wait_turn_terminal
from podium.bus import Subscriber
from podium.ids import new_queue_id, now_ts
from podium.turn_manager import PublishEnqueued, PublishStarted
from test_publish_orchestrated import TEMPLATE, install_runner

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"


def fake_config(podium_config):
    """baton_exec 指向受控脚本（默认立即退出 0）。"""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


def subscribe(pod, session_id: str) -> Subscriber:
    """订阅会话作用域，收集全部下行帧（queue / turn 帧顺序断言用）。"""
    sub: Subscriber = Subscriber(maxsize=500, on_overflow=lambda: None)
    pod.bus.subscribe(subscriber=sub, session_id=session_id, sub_id=f"test-{session_id}")
    return sub


def drain_frames(sub: Subscriber) -> list[dict]:
    frames = []
    while not sub.queue.empty():
        frames.append(sub.queue.get_nowait())
    return frames


async def eventually(check, timeout: float = 10.0):
    """轮询等待 check() 为真并返回其值（超时断言失败）。"""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        result = await check()
        if result:
            return result
        if loop.time() > deadline:
            raise AssertionError("条件在期限内未满足")
        await asyncio.sleep(0.05)


async def make_busy(pod, session_id: str, text: str = "A"):
    """伪造会话忙：登记一个无进程无任务的在途上下文（终态由测试显式触发）。"""
    return await pod.turn_manager._open_turn_locked(  # noqa: SLF001 - 测试伪造在途
        session_id=session_id,
        provider="fake",
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": text}],
        single_identity="__single__:fake",
    )


async def insert_queued(pod, session_id: str, text: str, **overrides) -> str:
    """直接经 store 插入一条排队行（返回 queue_id）。"""
    queue_id = overrides.pop("queue_id", new_queue_id())
    await pod.store.insert_queued_task(
        queue_id=queue_id,
        session_id=session_id,
        workdir=overrides.pop("workdir", "/tmp/x"),
        prompt_blocks=[{"type": "text", "text": text}],
        created_at=overrides.pop("created_at", now_ts()),
        provider=overrides.pop("provider", "fake"),
        **overrides,
    )
    return queue_id


PROMPT = {"type": "text", "text": "hi"}


async def publish_or_enqueue(pod, session_id: str, text: str):
    return await pod.turn_manager.publish_or_enqueue(
        session_id=session_id,
        provider="fake",
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": text}],
    )


# ---- 忙时入队 ----


@pytest.mark.asyncio
async def test_busy_publish_enqueues(podium_config) -> None:
    """忙时 publish_or_enqueue：返回入队结果、行落库、turns 表无新行、enqueue 帧。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        sub = subscribe(pod, sid)
        ctx_a = await make_busy(pod, sid, "A")

        result = await publish_or_enqueue(pod, sid, "任务B")
        assert isinstance(result, PublishEnqueued)
        rows = await pod.store.list_queued_tasks(sid)
        assert [row["queue_id"] for row in rows] == [result.queue_id]
        row = rows[0]
        assert row["provider"] == "fake"
        assert row["workdir"] == "/tmp/x"
        assert json.loads(row["prompt_json"]) == [{"type": "text", "text": "任务B"}]
        # 排队行不是 turn：turns 表只有 A 一行
        _, total = await pod.store.list_turns(sid, 50, 0)
        assert total == 1
        # enqueue 帧广播（item 含完整 prompt 块）
        frames = drain_frames(sub)
        enqueue = [f for f in frames if f.get("frame") == "queue" and f["action"] == "enqueue"]
        assert len(enqueue) == 1
        assert enqueue[0]["item"]["prompt"] == [{"type": "text", "text": "任务B"}]
        assert enqueue[0]["queued_count"] == 1

        # A 终态 → 钩子排空 → B 自动开始执行
        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        turns, total = await eventually(lambda: _two_turns(pod, sid))
        assert total == 2
        turn_b_row = next(
            t for t in turns if t["prompt_json"] == '[{"type": "text", "text": "任务B"}]'
        )
        row_b = await wait_turn_terminal(pod.store, turn_b_row["turn_id"])
        assert row_b["status"] in ("completed", "incomplete")  # 受控 baton 无握手 → 可能 incomplete
        # 队列已清空
        assert await pod.store.count_queued_tasks(sid) == 0


async def _two_turns(pod, session_id: str):
    turns, total = await pod.store.list_turns(session_id, 50, 0)
    return (turns, 2) if total == 2 else (None, total)


# ---- 排空：队首出队、其余保留 ----


@pytest.mark.asyncio
async def test_drain_dequeues_head_keeps_rest_in_order(podium_config) -> None:
    """队列 [B, C]：A 终态后 B 先出队执行，C 等 B 终态后再执行（FIFO）。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        ctx_a = await make_busy(pod, sid, "A")
        await publish_or_enqueue(pod, sid, "任务B")
        await publish_or_enqueue(pod, sid, "任务C")
        assert await pod.store.count_queued_tasks(sid) == 2

        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        # B 先出队（队列剩 C 一行）
        row_b = await eventually(lambda: _find_turn_by_prompt(pod, sid, "任务B"))
        assert await pod.store.count_queued_tasks(sid) == 1
        await wait_turn_terminal(pod.store, row_b["turn_id"])
        # B 终态 → C 出队
        row_c = await eventually(lambda: _find_turn_by_prompt(pod, sid, "任务C"))
        await wait_turn_terminal(pod.store, row_c["turn_id"])
        assert await pod.store.count_queued_tasks(sid) == 0
        # FIFO：B 的创建时刻早于 C
        assert row_b["created_at"] <= row_c["created_at"]


async def _find_turn_by_prompt(pod, session_id: str, text: str):
    turns, _ = await pod.store.list_turns(session_id, 50, 0)
    wanted = json.dumps([{"type": "text", "text": text}], ensure_ascii=False)
    for row in turns:
        if row["prompt_json"] == wanted:
            return row
    return None


# ---- 两条终态路径都触发钩子 ----


@pytest.mark.asyncio
async def test_orchestrated_finalize_triggers_drain(podium_config) -> None:
    """编排 turn 终态（Engine._finalize_turn）同样排空队列：预置的排队编排
    任务在编排 turn 终态后自动出队并以模板快照执行。"""
    async with running_podium(podium_config) as pod:
        sid = await make_session(pod.store)
        body = dict(TEMPLATE, name="queued-orch")
        await pod.store.insert_template(
            name="queued-orch",
            version=2,
            body_json=json.dumps(body, ensure_ascii=False),
            created_at="t",
            updated_at="t",
        )
        await insert_queued(
            pod,
            sid,
            "排队编排任务",
            template_name="queued-orch",
            template_version=2,
            template_json=json.dumps(body, ensure_ascii=False),
        )
        install_runner(pod, {"a": "OUT", "b": "完成"})  # noqa: SLF001 - 测试布线
        template_row = await pod.store.get_template("queued-orch")
        ctx = await pod.turn_manager.publish_orchestrated_turn(
            session_id=sid,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "T1"}],
            template_row=template_row,
        )
        await wait_turn_terminal(pod.store, ctx.turn_id)

        queued_turn = await eventually(lambda: _find_turn_by_prompt(pod, sid, "排队编排任务"))
        assert queued_turn["mode"] == "orchestrated"
        assert queued_turn["template_name"] == "queued-orch"
        assert queued_turn["template_version"] == 2
        row = await wait_turn_terminal(pod.store, queued_turn["turn_id"])
        assert row["status"] == "completed"
        # 队列清空
        assert await pod.store.count_queued_tasks(sid) == 0


# ---- FIFO 不变量：空闲 + 队列非空 → 后来者入队、队首启动 ----


@pytest.mark.asyncio
async def test_publish_when_idle_but_queue_nonempty_keeps_fifo(podium_config) -> None:
    """空闲但队列非空时发布：新输入排到队尾，队首立刻开始（竞态分支）。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        await insert_queued(pod, sid, "排队的B")

        result = await publish_or_enqueue(pod, sid, "后来的C")
        assert isinstance(result, PublishEnqueued)
        # 队首 B 立即开始执行
        row_b = await eventually(lambda: _find_turn_by_prompt(pod, sid, "排队的B"))
        assert row_b["status"] in ("pending", "running")
        # C 留在队列（唯一一行）
        rows = await pod.store.list_queued_tasks(sid)
        assert len(rows) == 1
        assert json.loads(rows[0]["prompt_json"]) == [{"type": "text", "text": "后来的C"}]
        await wait_turn_terminal(pod.store, row_b["turn_id"])
        # B 终态 → C 出队执行
        row_c = await eventually(lambda: _find_turn_by_prompt(pod, sid, "后来的C"))
        await wait_turn_terminal(pod.store, row_c["turn_id"])


# ---- 抢占（run_now） ----


@pytest.mark.asyncio
async def test_run_now_preempts_and_preferred_dequeues_first(podium_config) -> None:
    """忙时 run_now：优先标记置位 + 当前 turn 收到取消；当前 turn 终态后
    优先项（非队首）出队，出队后标记立即清除。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        ctx_a = await make_busy(pod, sid, "A")
        await publish_or_enqueue(pod, sid, "任务X")
        queue_y = await publish_or_enqueue(pod, sid, "任务Y")

        result = await pod.turn_manager.queue_manager.run_now(sid, queue_y.queue_id)
        assert result["status"] == "preempting"
        assert result["preempting_turn_id"] == ctx_a.turn_id
        assert pod.turn_manager.queue_manager.preferred_next(sid) == queue_y.queue_id
        # 重复 run_now 同一项：幂等（标记不变）
        again = await pod.turn_manager.queue_manager.run_now(sid, queue_y.queue_id)
        assert again["status"] == "preempting"
        assert pod.turn_manager.queue_manager.preferred_next(sid) == queue_y.queue_id

        # A 终态 → 优先项 Y（非队首 X）出队
        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        row_y = await eventually(lambda: _find_turn_by_prompt(pod, sid, "任务Y"))
        # 出队后标记立即清除
        assert pod.turn_manager.queue_manager.preferred_next(sid) is None
        assert await pod.store.count_queued_tasks(sid) == 1  # X 还在队列
        await wait_turn_terminal(pod.store, row_y["turn_id"])
        # Y 终态 → X 出队
        row_x = await eventually(lambda: _find_turn_by_prompt(pod, sid, "任务X"))
        await wait_turn_terminal(pod.store, row_x["turn_id"])
        assert await pod.store.count_queued_tasks(sid) == 0


@pytest.mark.asyncio
async def test_run_now_later_click_wins(podium_config) -> None:
    """对不同项连续 run_now：后点优先（标记被覆盖，前一项退回普通排队）。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        await make_busy(pod, sid, "A")
        queue_x = await publish_or_enqueue(pod, sid, "任务X")
        queue_y = await publish_or_enqueue(pod, sid, "任务Y")
        qm = pod.turn_manager.queue_manager
        await qm.run_now(sid, queue_x.queue_id)
        assert qm.preferred_next(sid) == queue_x.queue_id
        await qm.run_now(sid, queue_y.queue_id)
        assert qm.preferred_next(sid) == queue_y.queue_id
        # 两行都还在队列（排队行保留到真正出队）
        assert await pod.store.count_queued_tasks(sid) == 2


@pytest.mark.asyncio
async def test_withdraw_preferred_falls_back_to_head(podium_config) -> None:
    """撤销优先项：标记清除，排空回落队首。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        ctx_a = await make_busy(pod, sid, "A")
        await publish_or_enqueue(pod, sid, "任务X")
        queue_y = await publish_or_enqueue(pod, sid, "任务Y")
        qm = pod.turn_manager.queue_manager
        await qm.run_now(sid, queue_y.queue_id)
        assert qm.preferred_next(sid) == queue_y.queue_id

        assert await qm.withdraw(sid, queue_y.queue_id) is True
        assert qm.preferred_next(sid) is None
        assert await pod.store.count_queued_tasks(sid) == 1

        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        row_x = await eventually(lambda: _find_turn_by_prompt(pod, sid, "任务X"))
        await wait_turn_terminal(pod.store, row_x["turn_id"])
        # 队列里没有 Y 的任何痕迹
        assert await _find_turn_by_prompt(pod, sid, "任务Y") is None


@pytest.mark.asyncio
async def test_stale_preferred_mark_falls_back_to_head(podium_config) -> None:
    """标记指向已不存在的行：排空时自动清除并回落队首。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        ctx_a = await make_busy(pod, sid, "A")
        await publish_or_enqueue(pod, sid, "任务X")
        qm = pod.turn_manager.queue_manager
        qm._preferred_next[sid] = "qu_not_exists"  # noqa: SLF001 - 构造失效标记
        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        row_x = await eventually(lambda: _find_turn_by_prompt(pod, sid, "任务X"))
        await wait_turn_terminal(pod.store, row_x["turn_id"])
        assert qm.preferred_next(sid) is None


@pytest.mark.asyncio
async def test_run_now_not_found(podium_config) -> None:
    """排队行查无 / 已出队 → not_found（API 层转 404）。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        qm = pod.turn_manager.queue_manager
        assert (await qm.run_now(sid, "qu_missing"))["status"] == "not_found"
        queue_x = await insert_queued(pod, sid, "任务X")
        # 不属于该会话
        other = await make_session(pod.store)
        assert (await qm.run_now(other, queue_x))["status"] == "not_found"
        assert (await qm.withdraw(other, queue_x)) is False
        assert (await qm.withdraw(sid, queue_x)) is True
        assert (await qm.withdraw(sid, queue_x)) is False  # 已撤销，再撤落空


# ---- 出队失败 ----


@pytest.mark.asyncio
async def test_dequeue_failure_creates_failed_turn_and_continues(
    podium_config, monkeypatch
) -> None:
    """出队发布失败：经 create_failed_turn 显式构造 failed turn
    （error_code=dequeue_failed + 物化 user 消息），标记已清，队列继续下一项。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        sub = subscribe(pod, sid)
        ctx_a = await make_busy(pod, sid, "A")
        queue_b = await publish_or_enqueue(pod, sid, "会失败的B")
        await publish_or_enqueue(pod, sid, "任务C")
        qm = pod.turn_manager.queue_manager
        # B 置为优先项：出队失败同样要清标记
        qm._preferred_next[sid] = queue_b.queue_id  # noqa: SLF001

        orig = qm._publish_dequeued  # noqa: SLF001
        calls = {"n": 0}

        async def flaky(item, *, turn_id):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("workdir 在排队期间被删除")
            return await orig(item, turn_id=turn_id)

        monkeypatch.setattr(qm, "_publish_dequeued", flaky)

        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001

        # B：failed turn + user 消息物化 + 错误码
        failed = await eventually(lambda: _find_turn_by_prompt(pod, sid, "会失败的B"))
        assert failed["status"] == "failed"
        assert failed["error_code"] == "dequeue_failed"
        assert "workdir 在排队期间被删除" in failed["error_message"]
        messages, total = await pod.store.list_messages_by_turn(failed["turn_id"], 10, 0)
        assert total == 1
        assert messages[0]["role"] == "user"
        assert messages[0]["content_text"] == "会失败的B"
        # 标记已清 + 队列继续：C 正常出队执行
        assert qm.preferred_next(sid) is None
        row_c = await eventually(lambda: _find_turn_by_prompt(pod, sid, "任务C"))
        await wait_turn_terminal(pod.store, row_c["turn_id"])
        assert await pod.store.count_queued_tasks(sid) == 0
        # 帧：dequeue（B 的 turn_id = failed turn）+ failed turn 帧
        frames = drain_frames(sub)
        dequeues = [f for f in frames if f.get("action") == "dequeue"]
        assert dequeues[0]["turn_id"] == failed["turn_id"]


# ---- 启动排空 ----


@pytest.mark.asyncio
async def test_startup_drain_runs_head_when_idle(podium_config) -> None:
    """库内预置排队行 + 无在途：启动排空后队首自动执行。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        await insert_queued(pod, sid, "排队的B")
        assert await pod.store.count_queued_tasks(sid) == 1
        started = await pod.turn_manager.drain_startup_queues()
        assert started == 1
        row_b = await eventually(lambda: _find_turn_by_prompt(pod, sid, "排队的B"))
        await wait_turn_terminal(pod.store, row_b["turn_id"])
        assert await pod.store.count_queued_tasks(sid) == 0


@pytest.mark.asyncio
async def test_startup_drain_after_d14_recovery(podium_config) -> None:
    """D14 恢复（非终态 turn 置 incomplete → 无在途）后排空照常。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        # 预置一条「重启前遗留」的 running turn 行与一条排队行
        await pod.store.insert_turn(
            turn_id="tn_stale",
            session_id=sid,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            prompt_blocks=[PROMPT],
            status="running",
            created_at="t0",
        )
        await insert_queued(pod, sid, "排队的B")
        await pod.turn_manager.recover_on_startup()
        row = await pod.store.get_turn("tn_stale")
        assert row["status"] == "incomplete"
        started = await pod.turn_manager.drain_startup_queues()
        assert started == 1
        row_b = await eventually(lambda: _find_turn_by_prompt(pod, sid, "排队的B"))
        await wait_turn_terminal(pod.store, row_b["turn_id"])


# ---- 级联删除 ----


@pytest.mark.asyncio
async def test_delete_session_cascades_queue_and_preferred(podium_config) -> None:
    """删除会话：排队行级联清掉，优先标记一并清除。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        queue_x = await insert_queued(pod, sid, "任务X")
        qm = pod.turn_manager.queue_manager
        qm._preferred_next[sid] = queue_x  # noqa: SLF001
        async with (
            aiohttp.ClientSession() as session,
            session.delete(f"{pod.base_url}/api/sessions/{sid}") as resp,
        ):
            assert resp.status == 204
        assert await pod.store.count_queued_tasks(sid) == 0
        assert qm.preferred_next(sid) is None


# ---- 审阅修正：run_now 空闲路径发布失败 / 入队 provider 缺省回退 ----


@pytest.mark.asyncio
async def test_run_now_idle_publish_failure_returns_failed(podium_config, monkeypatch) -> None:
    """空闲路径 run_now 发布失败：返回 failed 形态（不是失真的 pending），
    turn 已按 dequeue_failed 收尾，队列继续推进下一项。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        qm = pod.turn_manager.queue_manager
        await insert_queued(pod, sid, "会失败的B")
        await insert_queued(pod, sid, "任务C")

        async def always_fail(item, *, turn_id):
            raise RuntimeError("workdir 在排队期间被删除")

        monkeypatch.setattr(qm, "_publish_dequeued", always_fail)
        result = await qm.run_now(sid, (await pod.store.list_queued_tasks(sid))[0]["queue_id"])
        assert result["status"] == "failed"
        failed = await pod.store.get_turn(result["turn_id"])
        assert failed["status"] == "failed"
        assert failed["error_code"] == "dequeue_failed"
        # 队列继续推进：C 出队（同样失败收尾，但队列清空、每项各有 failed turn）
        assert await pod.store.count_queued_tasks(sid) == 0


@pytest.mark.asyncio
async def test_enqueue_resolves_provider_default_and_fails_fast(podium_config) -> None:
    """入队 provider 缺省回退（设计 §4.2）：会话缺省值解析后入队；缺 provider
    且会话无缺省 → 入队即 fail-fast（不产生排队行）；编排模板步骤缺 provider
    同样 fail-fast。"""
    async with running_podium(fake_config(podium_config)) as pod:
        from podium.turn_manager import OrchestrationPublishError, ProviderMissing

        # 会话无缺省 provider
        sid = await make_session(pod.store, default_provider=None)
        await make_busy(pod, sid, "A")
        with pytest.raises(ProviderMissing):
            await pod.turn_manager.publish_or_enqueue(
                session_id=sid,
                provider=None,
                workdir="/tmp/x",
                prompt_blocks=[{"type": "text", "text": "任务B"}],
            )
        assert await pod.store.count_queued_tasks(sid) == 0  # fail-fast，无排队行

        # 会话有缺省 provider：解析后入队（排队行存解析值）
        sid_default = await make_session(pod.store)  # default_provider="fake"
        await make_busy(pod, sid_default, "A")
        result = await pod.turn_manager.publish_or_enqueue(
            session_id=sid_default,
            provider=None,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "任务B"}],
        )
        assert isinstance(result, PublishEnqueued)
        row = await pod.store.get_queued_task(result.queue_id)
        assert row["provider"] == "fake"

        # 编排：模板步骤与缺省都解析不出 provider → 入队即 fail-fast
        body = {
            "name": "no-provider",
            "entry": "a",
            "deliverables": [],
            "steps": {"a": {"config": "做 A"}},
            "transitions": [],
        }
        await pod.store.insert_template(
            name="no-provider",
            version=1,
            body_json=json.dumps(body),
            created_at="t",
            updated_at="t",
        )
        template_row = await pod.store.get_template("no-provider")
        # 用无缺省 provider 的会话（sid）：步骤与缺省都解析不出 → fail-fast
        with pytest.raises(OrchestrationPublishError):
            await pod.turn_manager.publish_or_enqueue(
                session_id=sid,
                provider=None,
                workdir="/tmp/x",
                prompt_blocks=[{"type": "text", "text": "编排B"}],
                template_row=template_row,
            )
        assert await pod.store.count_queued_tasks(sid_default) == 1  # 仍是简单任务那条


# ---- 帧顺序：终态帧 → dequeue 帧 → 新 turn pending 帧 ----


@pytest.mark.asyncio
async def test_frame_order_terminal_then_dequeue_then_pending(podium_config) -> None:
    """出队场景的帧顺序：上一个 turn 终态帧 → dequeue 帧 → 新 turn pending 帧。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        sub = subscribe(pod, sid)
        ctx_a = await make_busy(pod, sid, "A")
        queue_b = await publish_or_enqueue(pod, sid, "任务B")
        drain_frames(sub)  # 清掉此前的 pending / enqueue 帧

        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        await eventually(lambda: _find_turn_by_prompt(pod, sid, "任务B"))
        frames = drain_frames(sub)
        # 直接按序找三个关键帧：上一个 turn 终态 → dequeue → 新 turn pending
        seq = [
            (
                f["frame"],
                f.get("action") or (f["turn"]["status"] if f.get("frame") == "turn" else None),
                f.get("turn_id") or f.get("turn", {}).get("turn_id"),
            )
            for f in frames
        ]
        terminal_at = seq.index(("turn", "cancelled", ctx_a.turn_id))
        dequeue_at = next(i for i, f in enumerate(frames) if f.get("action") == "dequeue")
        assert dequeue_at > terminal_at
        dequeue_frame = frames[dequeue_at]
        # dequeue 帧带 queue_id → turn_id 映射
        assert dequeue_frame["queue_id"] == queue_b.queue_id
        pending_at = seq.index(("turn", "pending", dequeue_frame["turn_id"]))
        assert pending_at > dequeue_at


# ---- 直接发布结果形态回归 ----


@pytest.mark.asyncio
async def test_publish_or_enqueue_starts_when_idle(podium_config) -> None:
    """空闲且队列空：publish_or_enqueue 直接执行（PublishStarted），行为不变。"""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        result = await publish_or_enqueue(pod, sid, "任务A")
        assert isinstance(result, PublishStarted)
        assert result.ctx.task is not None
        row = await wait_turn_terminal(pod.store, result.ctx.turn_id)
        assert row["status"] in ("completed", "incomplete")
        assert await pod.store.count_queued_tasks(sid) == 0
