"""编排端到端测试（WBS C4）：真实 baton 进程 + WS 版受控 baton 全链路。

以设计文档 §8.3 dev-pipeline 为蓝本（archer → clara_review（marker 契约、
返工循环）→ saber（artifact + final_response）），经 HTTP 发布 → 真实
spawn → 真实 /ws/baton 通道 → 聚合 / 归因 / 对账 → 引擎转移评估 → 终态。

断言口径（clara 建议 5）：turn 终态 / jobs 序列 / 产物一律走 HTTP API
（turn 详情 / jobs 端点 / artifacts 端点）；store 直查仅保留无 API 的场景
（binding 表、job_transitions 审计表）。

覆盖（§10 C4 / §13）：
- 成功收尾：含一次契约驱动的返工循环（archer 迭代 2 次）、artifact 写入、
  final_response 取交付报告（而非中间审阅输出）、会话槽位 binding、
  消息归因；各步骤脚本配相同 message_id 前缀——真实复现「跨 job 同
  message_id」场景（schema v3 去重索引回归，clara 建议 1b）；
- 失败终止：verify 类步骤 otherwise → to=failed（terminated）；
- 取消：cancel API 打在编排 turn 在途 → turn cancelled、回复为空；
- 超时：模板 timeout_seconds 到点 → failed(turn_timeout)。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium

E2E_DIR = Path(__file__).parent
FAKE_BATON_WS = E2E_DIR / "fake_baton_ws.py"
TURN_TIMEOUT = 60.0

DEV_PIPELINE = {
    "name": "dev-pipeline",
    "entry": "archer",
    "deliverables": ["delivery_report"],
    "final_response": {"artifact": "delivery_report"},
    "steps": {
        "archer": {
            "provider": "fake",
            "config": "请完成方案设计",
            "artifact": {"name": "plan", "update_mode": "overwrite"},
        },
        "clara_review": {
            "provider": "fake",
            "extra_inputs": ["plan"],
            "config": "请审阅方案",
            "output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改"},
        },
        "saber": {
            "provider": "fake",
            "config": "请完成交付",
            "artifact": {"name": "delivery_report"},
        },
    },
    "transitions": [
        {"from": "archer", "when": {"status": "completed"}, "to": "clara_review"},
        {
            "from": "clara_review",
            "when": {"output.verdict": "需修改"},
            "to": "archer",
            "max_loops": 2,
        },
        {"from": "clara_review", "when": {"output.verdict": "通过"}, "to": "saber"},
        {"from": "saber", "when": {"status": "completed"}, "to": None},
    ],
}

VERIFY_PIPELINE = {
    "name": "verify-pipeline",
    "entry": "build",
    "steps": {
        "build": {"provider": "fake", "config": "构建"},
        "verify": {
            "provider": "fake",
            "config": "最终校验",
            "output": {"type": "marker", "name": "verdict", "pattern": "通过|不通过"},
        },
    },
    "transitions": [
        {"from": "build", "when": {"status": "completed"}, "to": "verify"},
        {"from": "verify", "when": {"output.verdict": "通过"}, "to": None},
        {"from": "verify", "when": "otherwise", "to": "failed", "message": "最终校验未通过"},
    ],
}


def orch_config(podium_config):
    from dataclasses import replace

    return replace(podium_config, baton_exec=str(FAKE_BATON_WS))


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        return resp.status, await resp.json()


async def create_template(pod, body: dict) -> None:
    status, resp = await http_json("POST", f"{pod.base_url}/api/templates", json=body)
    assert status == 201, resp


async def publish(pod, session_id: str, workdir: Path, template: str) -> str:
    status, body = await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={
            "conductor_template": template,
            "text": "请推进本次任务",
            "workdir": str(workdir),
        },
    )
    assert status == 202, body
    return body["turn_id"]


async def get_turn_detail(pod, session_id: str, turn_id: str) -> dict:
    status, detail = await http_json(
        "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"
    )
    assert status == 200
    return detail


async def get_jobs(pod, session_id: str, turn_id: str) -> list[dict]:
    status, body = await http_json(
        "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs"
    )
    assert status == 200
    return body["items"]


async def wait_turn_terminal(
    pod, session_id: str, turn_id: str, timeout: float = TURN_TIMEOUT
) -> dict:
    """轮询 turn 详情（HTTP API）直到终态，返回详情。"""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        detail = await get_turn_detail(pod, session_id, turn_id)
        if detail["status"] not in ("pending", "running"):
            return detail
        await asyncio.sleep(0.1)
    raise AssertionError(f"turn {turn_id} 未在 {timeout}s 内进入终态")


def write_scripts(script_dir: Path, scripts: dict[str, dict]) -> None:
    script_dir.mkdir(parents=True, exist_ok=True)
    for slot, spec in scripts.items():
        (script_dir / f"{slot}.json").write_text(
            json.dumps({"rounds": spec}, ensure_ascii=False), encoding="utf-8"
        )


# ---- 成功收尾（含契约驱动的返工循环） ----


@pytest.mark.asyncio
async def test_dev_pipeline_full_success_with_rework(podium_config, tmp_path) -> None:
    """dev-pipeline：clara 一次「需修改」返工 → 通过 → saber 交付 → 成功收尾。

    各步骤脚本配相同 message_id 前缀（跨 job 同 message_id，schema v3 去重
    索引回归——旧四列索引在本场景会 IntegrityError 使第二个 job 落库失败）。
    """
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "archer": [
                {
                    "texts": ["方案 v1"],
                    "usage": {"total_tokens": 10},
                    "message_id_prefix": "same-msg-",
                },
                {
                    "texts": ["方案 v2 修订版"],
                    "usage": {"total_tokens": 8},
                    "message_id_prefix": "same-msg-",
                },
            ],
            "clara_review": [
                {
                    "texts": ["审阅：需修改", "VERDICT: 需修改"],
                    "usage": {"total_tokens": 6},
                    "message_id_prefix": "same-msg-",
                },
                {
                    "texts": ["审阅：通过", "VERDICT: 通过"],
                    "usage": {"total_tokens": 4},
                    "message_id_prefix": "same-msg-",
                },
            ],
            "saber": [
                {
                    "texts": ["交付报告全文"],
                    "usage": {"total_tokens": 3},
                    "message_id_prefix": "same-msg-",
                }
            ],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, DEV_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "dev-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        # 成功收尾；final_response = saber 的交付报告（而非中间审阅输出）
        assert detail["status"] == "completed"
        assert detail["response"] == "交付报告全文"
        assert detail["mode"] == "orchestrated"
        assert detail["deliverables"] == ["delivery_report"]
        # jobs 序列（HTTP 端点）：archer 迭代 2 次（返工）、clara 迭代 2 次、saber 1 次
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [(j["step_id"], j["iteration"], j["status"]) for j in jobs] == [
            ("archer", 1, "completed"),
            ("clara_review", 1, "completed"),
            ("archer", 2, "completed"),
            ("clara_review", 2, "completed"),
            ("saber", 1, "completed"),
        ]
        # 对话槽位 = step id（每步骤独立续接）
        assert [j["conversation"] for j in jobs] == [
            "archer",
            "clara_review",
            "archer",
            "clara_review",
            "saber",
        ]
        # usage 汇总 = 各 job 累加
        assert detail["usage"]["total_tokens"] == 10 + 8 + 6 + 4 + 3
        # artifacts（HTTP 端点）：plan 为 archer 最新一轮；交付报告入 deliverable
        status, arts = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts"
        )
        by_name = {a["name"]: a for a in arts["items"]}
        assert by_name["plan"]["content"] == "方案 v2 修订版"
        assert by_name["delivery_report"]["content"] == "交付报告全文"
        # 消息按 job 归因（store 直查：消息 API 不区分 job，归因是 jobs 语义）
        archer2 = jobs[2]
        msgs = await pod.store.list_job_messages(turn_id, archer2["job_id"], role="assistant")
        assert msgs[0]["content_text"] == "方案 v2 修订版"
        # binding 按槽位写回（store 直查：binding 无对外查询 API）
        for slot in ("archer", "clara_review", "saber"):
            assert await pod.store.get_binding(session_id, "fake", slot) == f"sess_{slot}"
        # 转移审计（store 直查：审计表无 API）——5 次评估含一次返工回跳
        async with pod.store._conn.execute(  # noqa: SLF001 - 测试直查审计表
            "SELECT step_id, matched, next_step_id FROM job_transitions"
            " WHERE turn_id = ? ORDER BY id",
            (turn_id,),
        ) as cursor:
            transitions = await cursor.fetchall()
        assert [(t[0], t[2]) for t in transitions] == [
            ("archer", "clara_review"),
            ("clara_review", "archer"),
            ("archer", "clara_review"),
            ("clara_review", "saber"),
            ("saber", None),
        ]


# ---- 失败终止 ----


@pytest.mark.asyncio
async def test_verify_failure_terminates_turn(podium_config, tmp_path) -> None:
    """verify 不通过 → otherwise 命中 to=failed → turn failed(terminated)。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "build": [{"texts": ["构建完成"]}],
            "verify": [{"texts": ["校验不通过", "VERDICT: 不通过"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, VERIFY_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "verify-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "failed"
        assert detail["error_code"] == "terminated"
        assert detail["error_message"] == "最终校验未通过"
        assert detail["response"] is None  # 失败终态回复恒为空


# ---- 取消传播 ----


@pytest.mark.asyncio
async def test_cancel_orchestrated_turn_e2e(podium_config, tmp_path) -> None:
    """cancel API 打在编排 turn 在途：当前 job cancelled、turn 终态 cancelled。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "archer": [{"texts": ["慢慢做"], "sleep": 30}],
            "clara_review": [{"texts": ["审阅", "VERDICT: 通过"]}],
            "saber": [{"texts": ["交付"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, DEV_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "dev-pipeline")
        # 等 archer 的 fake baton attach（job 经 jobs 端点观察为 running）
        for _ in range(100):
            jobs = await get_jobs(pod, session_id, turn_id)
            if jobs and jobs[0]["status"] == "running":
                break
            await asyncio.sleep(0.1)
        status, body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "cancelled"
        assert detail["response"] is None
        # 当前 job（archer）收口为 cancelled；无后续步骤（jobs 端点断言）
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["archer"]
        assert jobs[0]["status"] == "cancelled"


# ---- turn 级超时 ----


@pytest.mark.asyncio
async def test_turn_timeout_e2e(podium_config, tmp_path) -> None:
    """模板 timeout_seconds 到点：停止推进，turn failed(turn_timeout)。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "archer": [{"texts": ["慢慢做"], "sleep": 30}],
            "clara_review": [{"texts": ["审阅", "VERDICT: 通过"]}],
            "saber": [{"texts": ["交付"]}],
        },
    )
    podium_config = orch_config(podium_config)
    template = {**DEV_PIPELINE, "timeout_seconds": 1}
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, template)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "dev-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=30)
        assert detail["status"] == "failed"
        assert detail["error_code"] == "turn_timeout"
        assert detail["response"] is None
        # 后续步骤（clara_review / saber）未执行
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["archer"]
