"""turn 步骤总数 steps_total 测试（W5 / G5）。

口径（api.md §4.2b）：
- m = 模板快照 steps 总数（含未执行步骤，human 步骤计入）。turn 详情与
  WS turn 帧新增 steps_total 字段：编排 turn 序列化时从 template_json
  快照求值，简单 turn 恒为 1；不新增数据库列；模板改版不影响历史 turn
  （快照口径）。
- n = 不重复的已执行步骤数：由前端从 jobs 数据计算——kind='step' 的 job
  按 step_id 去重计数（formatter job 是步骤的格式化执行，不算独立步骤；
  同一步骤多次迭代 / 返工只计 1）。本文件用同一口径对真实 job 行做断言。
"""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from conftest import make_session, running_podium, wait_turn_terminal
from podium.serializers import turn_to_api
from test_publish_orchestrated import TEMPLATE, ScriptedRunner, create_template, install_runner


class FormatAwareRunner(ScriptedRunner):
    """会调用 retry_decider 的 runner：formatter 的格式校验回调需要它触发。

    真实 JobRunner 在 job 每次执行后调用判定回调（格式校验 / 修复重跑）；
    基础 ScriptedRunner 不调用，formatter 场景必须补上。
    """

    async def run_job(self, ctx, *, retry_decider=None):
        while True:
            outcome = await super().run_job(ctx, retry_decider=None)
            if retry_decider is None or not await retry_decider(ctx):
                return outcome


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        body = await resp.json()
        return resp.status, body


def executed_step_count(jobs: list[dict]) -> int:
    """n 口径：kind='step' 的 job 按 step_id 去重计数（与前端同规则）。"""
    return len({j["step_id"] for j in jobs if j["kind"] == "step"})


# ---- 序列化单测（m 口径，不启动服务器） ----


def _turn_row(**overrides) -> dict:
    row = {
        "turn_id": "tn_x",
        "session_id": "cs_x",
        "status": "completed",
        "mode": "single",
        "template_name": None,
        "template_version": None,
        "template_json": None,
        "usage_json": None,
        "open_tool_calls_json": None,
        "response_text": None,
    }
    row.update(overrides)
    return row


def test_simple_turn_steps_total_is_one() -> None:
    """简单 turn 无模板快照：steps_total 恒为 1。"""
    assert turn_to_api(_turn_row())["steps_total"] == 1


def test_orchestrated_steps_total_counts_snapshot_steps() -> None:
    """编排 turn：steps_total = 模板快照 steps 总数（含 human 步骤）。"""
    template = {
        "name": "t",
        "version": 1,
        "entry": "a",
        "steps": {
            "a": {"provider": "fake", "config": "A"},
            "h": {"type": "human", "title": "确认"},
            "b": {"provider": "fake", "config": "B"},
        },
    }
    row = _turn_row(mode="orchestrated", template_json=json.dumps(template, ensure_ascii=False))
    assert turn_to_api(row)["steps_total"] == 3
    # template_json 本身仍不返回（G5 之前的行为不变）
    assert "template_json" not in turn_to_api(row)


def test_steps_total_falls_back_to_one_on_bad_snapshot() -> None:
    """快照缺失 / 非法 JSON / steps 缺失或为空：兜底为 1，序列化不炸。"""
    assert turn_to_api(_turn_row(mode="orchestrated", template_json="{oops"))["steps_total"] == 1
    assert turn_to_api(_turn_row(mode="orchestrated", template_json='"str"'))["steps_total"] == 1
    assert turn_to_api(_turn_row(mode="orchestrated", template_json="{}"))["steps_total"] == 1
    empty_steps = json.dumps({"name": "t", "version": 1, "steps": {}}, ensure_ascii=False)
    assert (
        turn_to_api(_turn_row(mode="orchestrated", template_json=empty_steps))["steps_total"] == 1
    )


# ---- 端到端：turn 详情与 WS turn 帧 ----


@pytest.mark.asyncio
async def test_orchestrated_detail_and_ws_frame_steps_total(podium_config, tmp_path) -> None:
    """编排 turn：详情与 WS turn 帧的 steps_total = 模板快照 steps 数。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "A 输出", "b": "B 输出"})
        session_id = await make_session(pod.store, default_provider="fake")
        session = aiohttp.ClientSession()
        ws = await session.ws_connect(f"ws://127.0.0.1:{pod.port}/ws/client")
        await ws.receive(timeout=5)  # hello
        await ws.send_str(json.dumps({"frame": "subscribe", "session_id": session_id}))
        await asyncio.wait_for(ws.receive(), timeout=5)  # sub_ack
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "demo-pipeline",
                "text": "编排",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        turn_id = body["turn_id"]
        row = await wait_turn_terminal(pod.store, turn_id)
        assert row["status"] == "completed"
        # turn 详情：steps_total = 快照 steps 数（TEMPLATE 两个步骤）
        status, detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"
        )
        assert status == 200
        assert detail["steps_total"] == 2
        # WS turn 帧（pending / running / completed 全生命周期）带同一值
        seen: list[int] = []
        try:
            while True:
                frame = await asyncio.wait_for(ws.receive(), timeout=1.0)
                if frame.type != aiohttp.WSMsgType.TEXT:
                    break
                data = json.loads(frame.data)
                if data.get("frame") == "turn" and data["turn_id"] == turn_id:
                    seen.append(data["turn"]["steps_total"])
        except TimeoutError:
            pass
        assert seen, "未收到 turn 帧"
        assert all(v == 2 for v in seen)
        await ws.close()
        await session.close()


@pytest.mark.asyncio
async def test_simple_turn_detail_steps_total_is_one(podium_config, tmp_path) -> None:
    """简单 turn：详情 steps_total 恒为 1。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"text": "单一", "workdir": str(tmp_path)},
        )
        assert status == 202
        await wait_turn_terminal(pod.store, body["turn_id"])
        status, detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{body['turn_id']}"
        )
        assert status == 200
        assert detail["steps_total"] == 1


@pytest.mark.asyncio
async def test_steps_total_follows_snapshot_after_template_revise(podium_config, tmp_path) -> None:
    """模板改版（PUT version 自增）后：新 turn 取新快照，旧 turn 数值不变。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "A", "b": "B"})
        session_id = await make_session(pod.store, default_provider="fake")
        status, first = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "demo-pipeline",
                "text": "第一版模板",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        first_turn = first["turn_id"]
        await wait_turn_terminal(pod.store, first_turn)
        # 改版：加一个步骤 c，version 自增
        revised = {
            **TEMPLATE,
            "steps": {
                **TEMPLATE["steps"],
                "c": {"provider": "fake", "config": "做 C"},
            },
            "transitions": [
                {"from": "a", "when": {"status": "completed"}, "to": "b"},
                {"from": "b", "when": {"status": "completed"}, "to": "c"},
                {"from": "c", "when": {"status": "completed"}, "to": None},
            ],
        }
        status, _ = await http_json(
            "PUT", f"{pod.base_url}/api/templates/demo-pipeline", json=revised
        )
        assert status == 200
        status, second = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "demo-pipeline",
                "text": "第二版模板",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        second_turn = second["turn_id"]
        await wait_turn_terminal(pod.store, second_turn)
        # 旧 turn 仍是改版前的快照（2 步）；新 turn 是新快照（3 步）
        status, first_detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{first_turn}"
        )
        assert status == 200 and first_detail["steps_total"] == 2
        status, second_detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{second_turn}"
        )
        assert status == 200 and second_detail["steps_total"] == 3


# ---- n 口径：kind='step' 按 step_id 去重（formatter 与多次迭代不计） ----

LOOP_TEMPLATE = {
    "name": "review-loop",
    "entry": "review",
    "formatter": {"provider": "fake"},
    "deliverables": ["report"],
    "steps": {
        "review": {
            "provider": "fake",
            "config": "审查",
            "artifact": {
                "name": "report",
                "format": {"type": "enum", "values": ["通过", "需修改"]},
            },
            "output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改"},
        },
        "manual": {"provider": "fake", "config": "人工汇报"},
    },
    "transitions": [
        {"from": "review", "when": {"output.verdict": "需修改"}, "to": "review", "max_loops": 1},
        {"from": "review", "when": "otherwise", "to": "manual"},
        {"from": "manual", "when": {"status": "completed"}, "to": None},
    ],
}


@pytest.mark.asyncio
async def test_step_progress_n_dedup_step_jobs(podium_config, tmp_path) -> None:
    """n 口径：review 迭代两轮 + formatter + manual——去重后 n=2（m=2）。

    formatter job 不算独立步骤；同一步骤多次迭代只计 1。
    """
    async with running_podium(podium_config) as pod:
        await create_template(pod, LOOP_TEMPLATE)
        scripted = FormatAwareRunner(
            pod.turn_manager._runner,  # noqa: SLF001 - 测试布线
            {
                "review": "初稿\nVERDICT: 需修改",
                "review__formatter": '```json\n"需修改"\n```',
                "manual": "人工报告",
            },
        )
        pod.turn_manager._runner = scripted  # noqa: SLF001 - 测试布线
        pod.turn_manager._engine._runner = scripted  # noqa: SLF001 - 测试布线
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "review-loop",
                "text": "审查",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        turn_id = body["turn_id"]
        row = await wait_turn_terminal(pod.store, turn_id)
        assert row["status"] == "completed"
        status, detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"
        )
        assert status == 200
        jobs = detail["jobs"]
        # 数据形态：review 迭代两轮（同 step_id 两个 kind='step' job），
        # 每轮各有一个 formatter job（step_id 也是 review）
        step_jobs = [j for j in jobs if j["kind"] == "step"]
        assert sorted((j["step_id"], j["iteration"]) for j in step_jobs) == [
            ("manual", 1),
            ("review", 1),
            ("review", 2),
        ]
        formatter_jobs = [j for j in jobs if j["kind"] == "formatter"]
        assert len(formatter_jobs) == 2
        # m = 快照 steps 总数；n = kind='step' 按 step_id 去重
        assert detail["steps_total"] == 2
        assert executed_step_count(jobs) == 2
