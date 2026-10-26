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
import sys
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


# ---- 人工请求（agent 发起，terminate 收尾） ----

QUESTION_PIPELINE = {
    "name": "question-pipeline",
    "entry": "ask",
    "final_response": {"artifact": "plan"},
    "steps": {
        "ask": {
            "provider": "fake",
            "config": "请先确认数据库类型",
            "artifact": {"name": "plan"},
            "on_human_request": "terminate",
        },
        "next": {"provider": "fake", "config": "继续做事"},
    },
    "transitions": [
        {"from": "ask", "when": {"status": "completed"}, "to": "next"},
        {"from": "next", "when": {"status": "completed"}, "to": None},
    ],
}

QUESTION_REQUEST = {
    "request_id": "hr_1",
    "kind": "question",
    "title": "请确认数据库类型",
    "description": "PostgreSQL 还是 MySQL",
    "options": ["PostgreSQL", "MySQL"],
}


@pytest.mark.asyncio
async def test_human_request_terminate_delivers_question(podium_config, tmp_path) -> None:
    """agent 发起人工请求（terminate）：turn 收尾为 completed +
    stop_reason=human_request（无错误码），回复 = 问题原文；配了 final_response
    也交付问题而不是产物；流程停在提问的步骤。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            # agent 收到终止错误码后没有任何输出（实测：opencode 的表现）
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "texts": [],
                    "stop_reason": "cancelled",
                }
            ],
            "next": [{"texts": ["不该执行"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, QUESTION_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "question-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"
        assert detail["stop_reason"] == "human_request"
        assert detail["error_code"] is None
        # 回复 = 问题原文（事件里的标题与正文合成）
        assert detail["response"] == "请确认数据库类型\nPostgreSQL 还是 MySQL"
        # 流程停在提问的步骤：后续步骤不执行
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask"]
        # 提问的步骤没达成目标 → 不写产物
        status, arts = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts"
        )
        assert arts["items"] == []


@pytest.mark.asyncio
async def test_human_request_terminate_keeps_agent_reply_with_question(
    podium_config, tmp_path
) -> None:
    """agent 自己把问题写进了最终回复 → 回复就是它的原文（不合成）。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "texts": ["我的问题是：PostgreSQL 还是 MySQL，请确认"],
                    "stop_reason": "end_turn",
                }
            ],
            "next": [{"texts": ["不该执行"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, QUESTION_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "question-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"
        assert detail["stop_reason"] == "human_request"
        assert detail["response"] == "我的问题是：PostgreSQL 还是 MySQL，请确认"


@pytest.mark.asyncio
async def test_cancel_while_human_request_pending_exits_baton(podium_config, tmp_path) -> None:
    """挂起中取消：决定已送达但 agent 还没收尾时取消 → baton 退出，turn 收口
    为 cancelled（不悬挂）。"""
    script_dir = tmp_path / "orch-scripts"
    resolve_dir = tmp_path / "resolves"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "texts": [],
                    # 决定送达后仍等着不收尾（等取消）
                    "human_request_wait": 30,
                }
            ],
            "next": [{"texts": ["不该执行"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(
        podium_config,
        spawn_env={
            "ORCH_SCRIPT_DIR": str(script_dir),
            "ORCH_RESOLVE_DIR": str(resolve_dir),
        },
    ) as pod:
        await create_template(pod, QUESTION_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "question-pipeline")
        # 等决定送达（baton 记盘）——此刻 baton 挂在等待收尾的状态
        resolve_file = resolve_dir / "ask.resolve.json"
        for _ in range(100):
            if resolve_file.exists():
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError("决定命令未送达 baton")
        status, body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        # baton 退出、turn 收口为 cancelled（15s 内收不到就是悬挂了）
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=15)
        assert detail["status"] == "cancelled"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask"]
        assert jobs[0]["status"] == "cancelled"


# ---- C5：human + 判断步骤组合路由（自由文本 → 判断步骤契约 → 分支） ----
HUMAN_JUDGE_PIPELINE = {
    "name": "human-judge",
    "entry": "note",
    "steps": {
        "note": {"type": "human", "config": "请写明诉求"},
        "judge": {
            "provider": "fake",
            "config": "请判断诉求能否自动处理",
            "output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改"},
        },
        "fix": {"provider": "fake", "config": "请修复"},
    },
    "transitions": [
        {"from": "note", "when": {"status": "completed"}, "to": "judge"},
        {"from": "judge", "when": {"output.verdict": "需修改"}, "to": "fix"},
        {"from": "judge", "when": {"output.verdict": "通过"}, "to": None},
        {"from": "fix", "when": {"status": "completed"}, "to": None},
    ],
}


@pytest.mark.asyncio
async def test_human_node_with_judge_step_e2e(podium_config, tmp_path) -> None:
    """human（自由文本，无契约）→ 判断步骤（真实 baton，marker 契约）→ 分支。

    人工意见全文经物化消息成为判断步骤的「上一步骤输出」；提交后引擎接续，
    判断为「需修改」路由到 fix；turn 成功收尾（fix 为终态步骤）。
    """
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "judge": [{"texts": ["判断：需修改", "VERDICT: 需修改"]}],
            "fix": [{"texts": ["修复完成"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, HUMAN_JUDGE_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "human-judge",
                "text": "请处理我的请求",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        turn_id = body["turn_id"]
        for probe in range(8):
            try:
                async with aiohttp.ClientSession() as s2, s2.get(f"{pod.base_url}/api/health") as r:
                    print(f"TRACE health[{probe}] = {r.status}", file=sys.stderr, flush=True)
            except Exception as exc:
                print(f"TRACE health[{probe}] EXC {exc!r}", file=sys.stderr, flush=True)
                break
            await asyncio.sleep(0.5)
        for _ in range(100):
            jobs = await get_jobs(pod, session_id, turn_id)
            if jobs and jobs[0]["status"] == "waiting_human":
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError("human job 未进入 waiting_human")
        print("REACH waiting", flush=True)
        row = (await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"))[
            1
        ]
        assert row["status"] == "running"
        # 人工提交（自由文本，无 verdict——note 未声明契约）
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"text": "请修复登录页的报错提示"},
        )
        assert status == 202
        print("REACH submitted", flush=True)
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        print("REACH terminal", detail["status"], detail["error_code"], flush=True)
        assert detail["status"] == "completed"
        assert detail["response"] == "修复完成"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [(j["step_id"], j["status"]) for j in jobs] == [
            ("note", "completed"),
            ("judge", "completed"),
            ("fix", "completed"),
        ]
        # 判断步骤经槽位 binding 续接（store 直查：binding 无对外查询 API）
        assert await pod.store.get_binding(session_id, "fake", "judge") == "sess_judge"


# ---- usage 键级汇总（W7 / T8）：含 formatter 同 job 重跑的累加路径 ----

FMT_PIPELINE = {
    "name": "fmt-pipeline",
    "entry": "writer",
    "deliverables": ["doc"],
    "final_response": {"artifact": "doc"},
    "steps": {
        "writer": {
            "provider": "fake",
            "config": "请写报告",
            "artifact": {"name": "doc", "format": {"type": "string", "max_length": 1000}},
        }
    },
    "transitions": [{"from": "writer", "when": {"status": "completed"}, "to": None}],
}


@pytest.mark.asyncio
async def test_usage_aggregation_includes_formatter_retry(podium_config, tmp_path) -> None:
    """turn.usage = 各 job 键级累加，formatter 重跑并入同一 job 行后再汇总。

    writer step 执行一次（input 1000 / output 500）；formatter 首轮输出没有
    ```json 围栏块 → 同 job 重跑（首轮 input 200 / output 100，次轮 input
    300 / output 150）——formatter job.usage 是两轮累加，turn.usage 是
    step + formatter 的累加。
    """
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "writer": [
                {"texts": ["报告全文"], "usage": {"input_tokens": 1000, "output_tokens": 500}}
            ],
            "writer__formatter": [
                {
                    "texts": ["没有围栏块的回复"],
                    "usage": {"input_tokens": 200, "output_tokens": 100},
                },
                {
                    "texts": ['```json\n"格式化后的报告"\n```'],
                    "usage": {"input_tokens": 300, "output_tokens": 150},
                },
            ],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, FMT_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "fmt-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"

        jobs = await get_jobs(pod, session_id, turn_id)
        assert [(j["step_id"], j["kind"], j["format_retry_count"]) for j in jobs] == [
            ("writer", "step", 0),
            ("writer", "formatter", 1),
        ]
        step_job, formatter_job = jobs
        assert step_job["usage"] == {"input_tokens": 1000, "output_tokens": 500}
        # formatter 重跑并入同一 job 行：两轮 usage 键级累加
        assert formatter_job["usage"] == {"input_tokens": 500, "output_tokens": 250}
        # turn 终态汇总 = step + formatter 各 job 行累加
        assert detail["usage"] == {"input_tokens": 1500, "output_tokens": 750}
