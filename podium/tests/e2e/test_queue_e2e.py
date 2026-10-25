"""排队队列 e2e（设计文档 §8.1 Q5：真实 baton 协议链路四路径）。

- 主路径：A 运行中经 HTTP 入队 B → A 自然完成 → B 自动执行且下发 prompt
  为桥接格式（含 A 的 response_text——验证 get_last_turn 语义经队列透明）；
  入队期间 GET /queue 的 B 项 prompt 为用户原始输入（无桥接 / 拼接内容，
  反向断言）；
- 抢占路径：run_now → A cancelled → 选中项（非队首）优先执行；
- 撤销路径：DELETE 后 A 完成 → 队首执行的不是被撤销项；
- 重启路径：排队行持久化在数据库（D-Q2），重启后启动排空自动执行队首
  （入队动作由主路径覆盖；本路径验证重启语义）。

断言口径与 C6 一致：下发 prompt 经 fake baton（fake_baton_ws）落盘逐字断言。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import aiohttp
import pytest

from conftest import find_turn_by_prompt, make_session, running_podium
from e2e.test_c6_bridge import read_prompt, write_scripts_local
from e2e.test_orchestration_e2e import orch_config


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        if resp.status == 204:
            return resp.status, {}
        return resp.status, await resp.json()


async def post_turn(pod, session_id: str, provider: str, workdir: Path, text: str) -> dict:
    status, body = await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={"provider": provider, "text": text, "workdir": str(workdir)},
    )
    assert status == 202, body
    return body


async def wait_turn(store, turn_id: str) -> dict:
    for _ in range(300):
        row = await store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.1)
    raise AssertionError("turn 未在期限内进入终态")


async def wait_for(check, timeout: float = 20.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        result = await check()
        if result:
            return result
        if loop.time() > deadline:
            raise AssertionError("条件在期限内未满足")
        await asyncio.sleep(0.1)


# ---- 主路径：忙时入队 → 自然完成 → 队首自动执行且桥接透明 ----


@pytest.mark.asyncio
async def test_enqueue_then_auto_dequeue_with_bridge(podium_config, tmp_path) -> None:
    """A（fake）运行中入队 B（fake2）→ A 自然完成 → B 自动执行；
    B 的下发 prompt 为桥接格式（含 A 的 response_text）；入队期间队列里的
    B 项 prompt 为用户原始输入。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    # 槽位脚本轮次共享计数：A 用第 1 轮（睡 3 秒模拟在途），B 用第 2 轮
    write_scripts_local(
        prompt_dir,
        {
            "main": [
                {"sleep": 3, "texts": ["A 的工作结果"]},
                {"texts": ["B 的工作结果"], "message_id_prefix": "msgb-"},
            ]
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        # A：直接开始执行（202 pending 形态）
        a = await post_turn(pod, session_id, "fake", tmp_path, "第一轮输入")
        assert a["status"] == "pending"
        # A 运行中入队 B：202 queued 形态
        b = await post_turn(pod, session_id, "fake2", tmp_path, "任务B")
        assert b["status"] == "queued"
        assert b["queue_id"].startswith("qu_")

        # 反向断言：队列里的 B 项 prompt = 用户原始输入（无桥接 / 拼接内容）
        status, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert status == 200
        assert listing["total"] == 1
        assert listing["items"][0]["prompt"] == [{"type": "text", "text": "任务B"}]
        assert "A 的工作结果" not in listing["items"][0]["prompt"][0]["text"]

        # A 自然完成 → 队首 B 自动执行
        row_a = await wait_turn(pod.store, a["turn_id"])
        assert row_a["status"] == "completed"
        turn_b = await wait_for(lambda: find_turn_by_prompt(pod.store, session_id, "任务B"))
        row_b = await wait_turn(pod.store, turn_b["turn_id"])
        assert row_b["status"] == "completed"
        # 队列已清空
        _, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert listing["total"] == 0

        # 桥接透明：B 的下发 prompt 含用户输入 + A 的 response_text（get_last_turn
        # 取到的是刚执行完的 A，排队行不在 turns 表）
        prompt = read_prompt(prompt_dir, "main")
        text = prompt[0]["text"]
        assert "任务B" in text  # 用户原始输入
        assert "A 的工作结果" in text  # 上一轮（A）的 final response
        # 桥接格式细节（四段标题的完整形态与拼接顺序）以 C6 用例
        # （e2e/test_c6_bridge.py）为准，此处只验内容来源正确
        assert "# 用户输入" in text and "# 上一轮任务的结果" in text and "# 背景说明" in text


# ---- 抢占路径：run_now → A cancelled → 选中项（非队首）优先执行 ----


@pytest.mark.asyncio
async def test_run_now_preempts_running_turn(podium_config, tmp_path) -> None:
    """A 运行中、队列 [X, Y]：run(Y) → A cancelled → Y（非队首）先执行，
    X 等 Y 终态后再执行。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    # 轮次与 turn 的对应关系：槽位脚本按「每个 baton 进程恰消耗一轮」计数，
    # A 的取消收尾（emit turn_finished(cancelled)）不额外消耗脚本轮——
    # 即 A=第 1 轮、Y=第 2 轮、X=第 3 轮。下面的结果断言钉死这一对应，
    # 防止掩盖「取消后 baton 多跑 / 少跑一轮」的行为假设。
    write_scripts_local(
        prompt_dir,
        {
            "main": [
                {"sleep": 10, "texts": ["A 的工作结果"]},
                {"texts": ["Y 的工作结果"]},
                {"texts": ["X 的工作结果"]},
            ]
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        a = await post_turn(pod, session_id, "fake", tmp_path, "第一轮输入")
        x = await post_turn(pod, session_id, "fake", tmp_path, "任务X")
        y = await post_turn(pod, session_id, "fake2", tmp_path, "任务Y")
        assert x["status"] == "queued" and y["status"] == "queued"

        # 等 A 的 baton WS attach 完成（否则取消走 SIGTERM 兜底，终态是
        # incomplete 而不是 cancelled——命令路径才是本用例要验证的语义）
        async def attached():
            ctx = pod.turn_manager.active_turn_by_id(a["turn_id"])
            return ctx is not None and ctx.connection is not None

        await wait_for(attached)

        # run Y（非队首）→ 抢占形态 + A 被取消
        status, body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/queue/{y['queue_id']}/run"
        )
        assert status == 202
        assert body["status"] == "preempting"
        assert body["preempting_turn_id"] == a["turn_id"]
        row_a = await wait_turn(pod.store, a["turn_id"])
        assert row_a["status"] == "cancelled"

        # 选中项 Y（非队首）优先出队执行
        turn_y = await wait_for(lambda: find_turn_by_prompt(pod.store, session_id, "任务Y"))
        assert await pod.store.count_queued_tasks(session_id) == 1  # X 还在队列
        await wait_turn(pod.store, turn_y["turn_id"])
        # 落盘结果断言：Y 恰好消费自己的那轮脚本（钉死轮次与 turn 的对应，
        # 见上方脚本注释——A 的取消收尾不多耗一轮）
        job_y = (await pod.store.list_jobs_by_turn(turn_y["turn_id"]))[0]
        assert (
            await pod.store.get_job_response_text(turn_y["turn_id"], job_y["job_id"])
            == "Y 的工作结果"
        )
        # Y 终态 → X 出队
        turn_x = await wait_for(lambda: find_turn_by_prompt(pod.store, session_id, "任务X"))
        await wait_turn(pod.store, turn_x["turn_id"])
        job_x = (await pod.store.list_jobs_by_turn(turn_x["turn_id"]))[0]
        assert (
            await pod.store.get_job_response_text(turn_x["turn_id"], job_x["job_id"])
            == "X 的工作结果"
        )
        _, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert listing["total"] == 0


# ---- 撤销路径：DELETE 后队首执行的不是被撤销项 ----


@pytest.mark.asyncio
async def test_withdrawn_item_never_executes(podium_config, tmp_path) -> None:
    """A 运行中、队列 [B, C]：撤销 B → A 完成后队首执行的是 C，B 永不出现在
    turn 列表（历史无残留）。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(
        prompt_dir,
        {
            "main": [
                {"sleep": 2, "texts": ["A 的工作结果"]},
                {"texts": ["C 的工作结果"]},
            ]
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        a = await post_turn(pod, session_id, "fake", tmp_path, "第一轮输入")
        b = await post_turn(pod, session_id, "fake2", tmp_path, "被撤销的B")
        await post_turn(pod, session_id, "fake", tmp_path, "任务C")

        status, _ = await http_json(
            "DELETE", f"{pod.base_url}/api/sessions/{session_id}/queue/{b['queue_id']}"
        )
        assert status == 204
        # 已出队 / 查无 → 404
        status, _ = await http_json(
            "DELETE", f"{pod.base_url}/api/sessions/{session_id}/queue/{b['queue_id']}"
        )
        assert status == 404

        row_a = await wait_turn(pod.store, a["turn_id"])
        assert row_a["status"] == "completed"
        # 队首执行的是 C，不是被撤销的 B
        turn_c = await wait_for(lambda: find_turn_by_prompt(pod.store, session_id, "任务C"))
        await wait_turn(pod.store, turn_c["turn_id"])
        assert await find_turn_by_prompt(pod.store, session_id, "被撤销的B") is None
        _, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert listing["total"] == 0


# ---- 重启路径：排队行持久化，重启后启动排空自动执行队首 ----


@pytest.mark.asyncio
async def test_restart_drains_queued_head(podium_config, tmp_path) -> None:
    """排队行持久化在数据库（D-Q2：行在 = 在等）：重启后启动排空对「有排队
    且无在途」的会话自动执行队首。入队动作本身由主路径覆盖；本路径验证
    重启语义（优雅关停期间终态钩子会排空队列，故用持久化行构造确定性场景）。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"main": [{"texts": ["重启后的工作结果"]}]})
    # 两实例共用同一 home（数据库持久化）
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        # 直接落一条排队行（跨重启存续的数据形态；等价于重启前经 HTTP 入队）
        await pod.store.insert_queued_task(
            queue_id="qu_restart",
            session_id=session_id,
            provider="fake",
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "重启前的任务"}],
            created_at="2026-10-26T00:00:00.000Z",
        )
        # 排队行的持久化载体是数据库文件：重启前先确认它真实存在（第一个
        # 断言冗余但直观），否则第二个实例起的是空库、启动排空无行可排
        # （用例失去意义）
        assert podium_config.home.exists()
        assert (podium_config.home / "podium.db").exists()

    # 重启：第二个实例——启动排空（D14 恢复之后）自动执行队首
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        turn = await wait_for(lambda: find_turn_by_prompt(pod.store, session_id, "重启前的任务"))
        row = await wait_turn(pod.store, turn["turn_id"])
        assert row["status"] == "completed"
        # 排队行已被出队删除
        assert await pod.store.get_queued_task("qu_restart") is None
        _, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert listing["total"] == 0
