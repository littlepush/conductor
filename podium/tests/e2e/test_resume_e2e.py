"""维度二接续（resume）的端到端测试（WBS P4；设计文档 §4.6 / §8）。

覆盖：取消后接续、失败后接续、重启后接续、terminate→回答→接续全链路、
`to:"failed"` 终止不可接续、断开步骤为入口步骤（上一步骤输出省略）、
断开步骤为 human 步骤（重新等待）、模板快照不一致拒绝接续转 restart、
声明的 key 无值转 restart、接续链预算跨多环累计、接续链超限转 restart、
同模板槽位续接、append 产物链上连续累积。

另含上一阶段（P3）遗留的一条：WS 断开期间提交答案 → 重连后补发。

断言口径与既有 e2e 一致：turn 终态 / jobs 序列 / 产物一律走 HTTP API；
store 直查仅保留无 API 的场景（binding 表、转移审计表）。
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

QUESTION_REQUEST = {
    "request_id": "hr_1",
    "kind": "question",
    "title": "请确认数据库类型",
    "description": "PostgreSQL 还是 MySQL",
    "options": ["PostgreSQL", "MySQL"],
}

# 基本流水线：ask（入口）→ next；ask 失败即断开
RESUME_PIPELINE = {
    "name": "resume-pipeline",
    "entry": "ask",
    "on_abnormal_exit": "resume",
    "steps": {
        "ask": {"provider": "fake", "config": "先问再做"},
        "next": {"provider": "fake", "config": "继续做事"},
    },
    "transitions": [
        {"from": "ask", "when": {"status": "completed"}, "to": "next"},
        {"from": "next", "when": {"status": "completed"}, "to": None},
    ],
}

# 提问步骤不在入口：接续时「上一步骤输出」取进入它那条规则的来源 job 输出
ASK_PIPELINE = {
    "name": "ask-pipeline",
    "entry": "prep",
    "on_abnormal_exit": "resume",
    "steps": {
        "prep": {"provider": "fake", "config": "先准备"},
        "ask": {"provider": "fake", "config": "问清楚再做事"},
        "next": {"provider": "fake", "config": "继续做事"},
    },
    "transitions": [
        {"from": "prep", "when": {"status": "completed"}, "to": "ask"},
        {"from": "ask", "when": {"status": "completed"}, "to": "next"},
        {"from": "next", "when": {"status": "completed"}, "to": None},
    ],
}

# 显式失败终止：to:"failed" 的规则不属于可接续范围
FAILED_PIPELINE = {
    "name": "failed-pipeline",
    "entry": "ask",
    "on_abnormal_exit": "resume",
    "steps": {
        "ask": {"provider": "fake", "config": "先做"},
        "verify": {"provider": "fake", "config": "最终校验"},
    },
    "transitions": [
        {"from": "ask", "when": {"status": "completed"}, "to": "verify"},
        {"from": "verify", "when": "otherwise", "to": "failed", "message": "此路不通"},
    ],
}

# 断开步骤是 human 步骤：接续后重新进入等待
HUMAN_PIPELINE = {
    "name": "human-pipeline",
    "entry": "ask",
    "on_abnormal_exit": "resume",
    "steps": {
        "ask": {"provider": "fake", "config": "先问再做"},
        "gate": {"type": "human", "config": "等待人工确认"},
        "next": {"provider": "fake", "config": "继续做事"},
    },
    "transitions": [
        {"from": "ask", "when": {"status": "completed"}, "to": "gate"},
        {"from": "gate", "when": {"status": "completed"}, "to": "next"},
        {"from": "next", "when": {"status": "completed"}, "to": None},
    ],
}

# 断开步骤声明的 key 在链上没有值：接续条件不满足，转 restart
KEY_PIPELINE = {
    "name": "key-pipeline",
    "entry": "a",
    "on_abnormal_exit": "resume",
    "steps": {
        "a": {"provider": "fake", "config": "做 A", "artifact": {"name": "plan"}},
        "b": {"provider": "fake", "config": "做 B", "extra_inputs": ["plan"]},
        "c": {"provider": "fake", "config": "做 C"},
    },
    "transitions": [
        {"from": "a", "when": {"status": "completed"}, "to": "b"},
        {"from": "b", "when": {"status": "completed"}, "to": "c"},
        {"from": "c", "when": {"status": "completed"}, "to": None},
    ],
}

# 返工循环：循环预算跨接续链累计（review 失败 → 回到 work，额度用完为止）
LOOP_PIPELINE = {
    "name": "loop-pipeline",
    "entry": "work",
    "on_abnormal_exit": "resume",
    "steps": {
        "work": {"provider": "fake", "config": "干活", "artifact": {"name": "plan"}},
        "review": {"provider": "fake", "config": "审阅", "extra_inputs": ["plan"]},
        "c": {"provider": "fake", "config": "收尾"},
    },
    "transitions": [
        {"from": "work", "when": {"status": "completed"}, "to": "review"},
        {"from": "review", "when": {"status": "failed"}, "to": "work", "max_loops": 1},
        {"from": "review", "when": {"status": "completed"}, "to": "c"},
        {"from": "c", "when": {"status": "completed"}, "to": None},
    ],
}

# append 产物：累积范围是本接续链内（同一个写入步骤跨环再写一次）
APPEND_PIPELINE = {
    "name": "append-pipeline",
    "entry": "w",
    "on_abnormal_exit": "resume",
    "steps": {
        "w": {
            "provider": "fake",
            "config": "干活并记下过程",
            "artifact": {"name": "log", "update_mode": "append"},
            "output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改"},
        },
        "n": {"provider": "fake", "config": "检查"},
    },
    "transitions": [
        {"from": "w", "when": {"output.verdict": "需修改"}, "to": "n"},
        {"from": "w", "when": {"output.verdict": "通过"}, "to": None},
        {"from": "n", "when": {"status": "completed"}, "to": "w"},
    ],
}

# pause 等待：WS 断开期间提交答案 → 重连后补发
PAUSE_PIPELINE = {
    "name": "pause-pipeline",
    "entry": "ask",
    "steps": {
        "ask": {"provider": "fake", "config": "先问再答", "on_human_request": "pause"},
        "next": {"provider": "fake", "config": "继续做事"},
    },
    "transitions": [
        {"from": "ask", "when": {"status": "completed"}, "to": "next"},
        {"from": "next", "when": {"status": "completed"}, "to": None},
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


async def update_template(pod, name: str, body: dict) -> dict:
    status, resp = await http_json("PUT", f"{pod.base_url}/api/templates/{name}", json=body)
    assert status == 200, resp
    return resp


async def publish(
    pod, session_id: str, workdir: Path, template: str, text: str = "请推进本次任务"
) -> str:
    status, body = await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={
            "conductor_template": template,
            "text": text,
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


async def get_artifacts(pod, session_id: str, turn_id: str) -> dict:
    status, body = await http_json(
        "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts"
    )
    assert status == 200
    return {item["name"]: item for item in body["items"]}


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


async def wait_job_status(
    pod, session_id: str, turn_id: str, status: str, timeout: float = TURN_TIMEOUT
) -> dict:
    """轮询 job 列表直到某个 job 到达指定状态。"""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        for job in await get_jobs(pod, session_id, turn_id):
            if job["status"] == status:
                return job
        await asyncio.sleep(0.1)
    raise AssertionError(f"turn {turn_id} 的 job 未在 {timeout}s 内进入 {status}")


def write_scripts(script_dir: Path, scripts: dict[str, dict]) -> None:
    script_dir.mkdir(parents=True, exist_ok=True)
    for slot, spec in scripts.items():
        (script_dir / f"{slot}.json").write_text(
            json.dumps({"rounds": spec}, ensure_ascii=False), encoding="utf-8"
        )


def read_prompt(prompt_dir: Path, slot: str) -> str:
    """读某个槽位收到的 prompt 全文（fake baton 写在文件里）。"""
    return (prompt_dir / f"{slot}.prompt.json").read_text(encoding="utf-8")


async def wait_file(path: Path, timeout: float = 30.0) -> None:
    """等某个文件出现（fake baton 写的标记）。"""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if path.exists():
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"文件未在 {timeout}s 内出现：{path}")


# 同模板槽位续接：接续前后同一个步骤用同一个对话槽位
SLOT_PIPELINE = {
    "name": "slot-pipeline",
    "entry": "a",
    "on_abnormal_exit": "resume",
    "steps": {
        "a": {"provider": "fake", "config": "做 A"},
        "b": {"provider": "fake", "config": "做 B"},
        "c": {"provider": "fake", "config": "做 C"},
    },
    "transitions": [
        {"from": "a", "when": {"status": "completed"}, "to": "b"},
        {"from": "b", "when": {"status": "completed"}, "to": "c"},
        {"from": "c", "when": {"status": "completed"}, "to": None},
    ],
}

# ---- 取消后接续 ----


@pytest.mark.asyncio
async def test_resume_after_cancel(podium_config, tmp_path) -> None:
    """取消后接续：新 turn 从断开步骤（入口步骤）起跑，接续链可查。"""
    script_dir = tmp_path / "orch-scripts"
    prompt_dir = tmp_path / "orch-prompts"
    write_scripts(
        script_dir,
        {
            "ask": [{"sleep": 30, "texts": ["不该执行"]}, {"texts": ["A 做完了"]}],
            "next": [{"texts": ["做完了"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(
        podium_config,
        spawn_env={
            "ORCH_SCRIPT_DIR": str(script_dir),
            "ORCH_PROMPT_DIR": str(prompt_dir),
        },
    ) as pod:
        await create_template(pod, RESUME_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "resume-pipeline")
        # 等 baton 收到 prompt（连接已建立，取消命令才送得到）
        await wait_file(prompt_dir / "ask.prompt.json")
        # 取消：job 与 turn 都收尾为 cancelled
        status, _ = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "cancelled"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert jobs[0]["status"] == "cancelled"
        # 用户新输入 → 接续
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["response"] == "做完了"
        # 接续链：新 turn 指向上一环 turn
        assert detail2["resumed_from"] == turn_id
        assert detail["resumed_from"] is None
        # 从断开步骤（入口步骤 ask）起跑
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        assert [j["seq"] for j in jobs] == [1, 2]


# ---- 失败后接续 ----


@pytest.mark.asyncio
async def test_resume_after_failure(podium_config, tmp_path) -> None:
    """失败后接续：从断开步骤起跑；断开步骤是入口步骤时「上一步骤输出」
    整段省略。"""
    script_dir = tmp_path / "orch-scripts"
    prompt_dir = tmp_path / "orch-prompts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {"exit_code": 2, "stderr": "启动自检失败"},
                {"texts": ["A 做完了"]},
            ],
            "next": [{"texts": ["做完了"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(
        podium_config,
        spawn_env={
            "ORCH_SCRIPT_DIR": str(script_dir),
            "ORCH_PROMPT_DIR": str(prompt_dir),
        },
    ) as pod:
        await create_template(pod, RESUME_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "resume-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "failed"
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["resumed_from"] == turn_id
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        # 断开步骤是入口步骤：没有来源 job，「上一步骤输出」段整段省略
        prompt = read_prompt(prompt_dir, "ask")
        assert "上一步骤输出" not in prompt
        assert "用户输入" in prompt
        assert "再来一次" in prompt


# ---- 重启后接续 ----


@pytest.mark.asyncio
async def test_resume_after_restart_incomplete(podium_config, tmp_path) -> None:
    """重启后接续：重启恢复把未完成的 turn 置 incomplete（异常收尾的一种），
    用户新输入从断开步骤接着跑。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [{"texts": ["A 做完了"]}],
            "next": [{"texts": ["做完了"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, RESUME_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        # 模拟重启恢复后的库内状态：turn 与 job 置 incomplete
        template_row = await pod.store.get_template("resume-pipeline")
        body = json.loads(template_row["body_json"])
        body["version"] = template_row["version"]
        old_turn = "t_restart"
        await pod.store.insert_turn(
            turn_id=old_turn,
            session_id=session_id,
            provider="fake",
            agent=None,
            thought_level=None,
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "上一次的输入"}],
            status="pending",
            created_at="2026-10-21T00:00:00.000Z",
            mode="orchestrated",
            template_name=template_row["name"],
            template_version=template_row["version"],
            template_json=json.dumps(body, ensure_ascii=False),
        )
        old_job = "j_restart"
        await pod.store.insert_job(
            job_id=old_job,
            turn_id=old_turn,
            session_id=session_id,
            kind="step",
            step_id="ask",
            iteration=1,
            seq=1,
            provider="fake",
            agent=None,
            workdir=str(tmp_path),
            conversation="ask",
            thought_level=None,
            prompt_json="{}",
            status="pending",
            created_at="2026-10-21T00:00:00.000Z",
        )
        await pod.store.update_turn(old_turn, status="incomplete", error_code="server_restarted")
        await pod.store.update_job(old_job, status="incomplete", error_code="server_restarted")
        # 用户新输入 → 从断开步骤（ask）接续
        turn_id = await publish(pod, session_id, tmp_path, "resume-pipeline", text="继续")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"
        assert detail["resumed_from"] == old_turn
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]


# ---- terminate → 回答 → 接续 ----


@pytest.mark.asyncio
async def test_resume_after_human_request_terminate(podium_config, tmp_path) -> None:
    """terminate 收尾后接续：用户回答作为新输入，新 turn 从提问步骤起跑。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["请确认数据库类型"],
                },
                {"texts": ["拿到答案了"]},
            ],
            "next": [{"texts": ["做完了"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, RESUME_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "resume-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        # 人工请求收尾：completed + stop_reason=human_request，回复是问题原文
        assert detail["status"] == "completed"
        assert detail["stop_reason"] == "human_request"
        assert detail["response"] == "请确认数据库类型"
        # 用户回答 → 接续
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="用 PostgreSQL")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["resumed_from"] == turn_id
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]


@pytest.mark.asyncio
async def test_resume_terminate_does_not_carry_question_output(podium_config, tmp_path) -> None:
    """提问步骤自己的输出（问题原文）不进入重跑拼接：「上一步骤输出」取的是
    进入提问步骤那条规则的来源 job 输出。"""
    script_dir = tmp_path / "orch-scripts"
    prompt_dir = tmp_path / "orch-prompts"
    write_scripts(
        script_dir,
        {
            "prep": [{"texts": ["准备完成"]}],
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["请确认数据库类型"],
                },
                {"texts": ["拿到答案了"]},
            ],
            "next": [{"texts": ["做完了"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(
        podium_config,
        spawn_env={
            "ORCH_SCRIPT_DIR": str(script_dir),
            "ORCH_PROMPT_DIR": str(prompt_dir),
        },
    ) as pod:
        await create_template(pod, ASK_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "ask-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["stop_reason"] == "human_request"
        turn2 = await publish(pod, session_id, tmp_path, "ask-pipeline", text="用 PostgreSQL")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["resumed_from"] == turn_id
        # 提问步骤在第二轮收到的 prompt：来源是 prep 的输出，不是问题原文
        prompt = read_prompt(prompt_dir, "ask")
        assert "上一步骤输出" in prompt
        assert "准备完成" in prompt
        assert "PostgreSQL 还是 MySQL" not in prompt
        assert "用 PostgreSQL" in prompt


# ---- to:"failed" 终止不可接续 ----


@pytest.mark.asyncio
async def test_explicit_failed_termination_is_not_resumable(podium_config, tmp_path) -> None:
    """to:"failed" 规则的显式失败终止不是异常收尾：不可接续，按 restart 处理。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [{"texts": ["A 做完了"]}, {"texts": ["A 又做了一遍"]}],
            "verify": [{"exit_code": 2, "stderr": "校验失败"}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, FAILED_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "failed-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "failed"
        assert detail["error_code"] == "terminated"
        # 新输入 → 按 restart 处理（从入口步骤重跑）
        turn2 = await publish(pod, session_id, tmp_path, "failed-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["resumed_from"] is None
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["ask", "verify"]


# ---- 断开步骤为 human 步骤：重新等待 ----


@pytest.mark.asyncio
async def test_resume_human_step_waits_again(podium_config, tmp_path) -> None:
    """断开步骤是 human 步骤：接续后重新进入等待（用户新输入不自动当作该
    步骤的提交）。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [{"texts": ["A 做完了"]}],
            "next": [{"texts": ["做完了"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, HUMAN_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "human-pipeline")
        # human 步骤等待中 → 取消（异常收尾，断开步骤 = human 步骤）
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        status, _ = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "cancelled"
        # 新输入 → 从 human 步骤接续，重新进入等待
        turn2 = await publish(pod, session_id, tmp_path, "human-pipeline", text="继续")
        job = await wait_job_status(pod, session_id, turn2, "waiting_human")
        assert job["step_id"] == "gate"
        assert job["wait_kind"] == "declared"
        detail2 = await get_turn_detail(pod, session_id, turn2)
        assert detail2["status"] == "running"
        assert detail2["resumed_from"] == turn_id
        # 人工提交后流程继续
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn2}/human-input",
            json={"text": "确认通过"},
        )
        assert status == 202, body
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["gate", "next"]


# ---- 模板快照不一致 → 转 restart ----


@pytest.mark.asyncio
async def test_template_change_blocks_resume(podium_config, tmp_path) -> None:
    """模板被修订（版本不同）→ 快照不一致 → 拒绝接续，按 restart 处理。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [{"exit_code": 2, "stderr": "启动自检失败"}, {"texts": ["A 做完了"]}],
            "next": [{"texts": ["做完了"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, RESUME_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "resume-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "failed"
        # 修订模板（版本自增 → 快照不同）
        revised = {**RESUME_PIPELINE, "steps": {**RESUME_PIPELINE["steps"]}}
        revised["steps"]["ask"] = {**RESUME_PIPELINE["steps"]["ask"], "config": "换个说法"}
        await update_template(pod, "resume-pipeline", revised)
        # 新输入 → 按 restart 处理
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["resumed_from"] is None
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]


# ---- 声明的 key 无值 → 转 restart ----


@pytest.mark.asyncio
async def test_missing_extra_key_blocks_resume(podium_config, tmp_path) -> None:
    """断开步骤声明的 key 在接续链上没有值 → 接续条件不满足，按 restart
    处理（防御性检查：正常流程不会发生，这里直接构造该状态）。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "a": [{"texts": ["A1"]}],
            "b": [{"texts": ["B1"]}],
            "c": [{"texts": ["C1"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, KEY_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        # 构造上一环 turn：流程停在 b（b 的 job 失败），但产物 plan 从未写入
        template_row = await pod.store.get_template("key-pipeline")
        body = json.loads(template_row["body_json"])
        body["version"] = template_row["version"]
        old_turn = "t_nokey"
        await pod.store.insert_turn(
            turn_id=old_turn,
            session_id=session_id,
            provider="fake",
            agent=None,
            thought_level=None,
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "上一次的输入"}],
            status="pending",
            created_at="2026-10-21T00:00:00.000Z",
            mode="orchestrated",
            template_name=template_row["name"],
            template_version=template_row["version"],
            template_json=json.dumps(body, ensure_ascii=False),
        )
        old_job = "j_nokey"
        await pod.store.insert_job(
            job_id=old_job,
            turn_id=old_turn,
            session_id=session_id,
            kind="step",
            step_id="b",
            iteration=1,
            seq=1,
            provider="fake",
            agent=None,
            workdir=str(tmp_path),
            conversation="b",
            thought_level=None,
            prompt_json="{}",
            status="pending",
            created_at="2026-10-21T00:00:00.000Z",
        )
        await pod.store.update_turn(old_turn, status="failed", error_code="no_transition")
        await pod.store.update_job(old_job, status="failed", error_code="job_failed")
        # 用户新输入 → 链上找不到 plan → 按 restart 处理
        turn_id = await publish(pod, session_id, tmp_path, "key-pipeline", text="再来一次")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["resumed_from"] is None
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["a", "b", "c"]


# ---- 循环预算跨接续链累计 ----


@pytest.mark.asyncio
async def test_resume_budget_accumulates_across_chain(podium_config, tmp_path) -> None:
    """循环预算跨接续连续消耗：三环链上，最早一环用掉的额度仍然生效
    （逐环只取最近一环会丢掉更早环节的计数）。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "work": [{"texts": ["方案 v1"]}, {"texts": ["方案 v2"]}],
            "review": [
                {"exit_code": 2, "stderr": "审阅进程崩了"},
                {"exit_code": 2, "stderr": "审阅进程崩了"},
                {"exit_code": 2, "stderr": "审阅进程崩了"},
                {"exit_code": 2, "stderr": "审阅进程崩了"},
            ],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, LOOP_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        # 第一环：work → review（需修改，消耗返工额度）→ work → review 失败
        turn1 = await publish(pod, session_id, tmp_path, "loop-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn1)
        assert detail["status"] == "failed"
        jobs = await get_jobs(pod, session_id, turn1)
        assert [j["step_id"] for j in jobs] == ["work", "review", "work", "review"]
        # 第二环：从 review 接续；返工额度已在第一环用完 → 不再回到 work
        turn2 = await publish(pod, session_id, tmp_path, "loop-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "failed"
        assert detail2["resumed_from"] == turn1
        jobs2 = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs2] == ["review"]
        # 第三环：额度仍生效（最早一环的计数没有被丢掉）
        turn3 = await publish(pod, session_id, tmp_path, "loop-pipeline", text="再来一次")
        detail3 = await wait_turn_terminal(pod, session_id, turn3)
        assert detail3["status"] == "failed"
        assert detail3["resumed_from"] == turn2
        jobs3 = await get_jobs(pod, session_id, turn3)
        assert [j["step_id"] for j in jobs3] == ["review"]


# ---- 接续链超限 → 转 restart ----


@pytest.mark.asyncio
async def test_resume_chain_limit_blocks_resume(podium_config, tmp_path) -> None:
    """接续链长度超上限：按 restart 处理（上限 = 链上的 turn 个数，含新
    turn）。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [{"exit_code": 2, "stderr": "启动自检失败"}, {"texts": ["A 做完了"]}],
            "next": [{"texts": ["做完了"]}],
        },
    )
    template = {**RESUME_PIPELINE, "max_resume_depth": 2}
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, template)
        session_id = await make_session(pod.store, default_provider="fake")
        turn1 = await publish(pod, session_id, tmp_path, "resume-pipeline")
        await wait_turn_terminal(pod, session_id, turn1)
        # 第二环：链上有 2 个 turn，未超上限 → 接续
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["resumed_from"] == turn1
        # 第三环：链上将有 3 个 turn，超上限 → 按 restart 处理
        turn3 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="再来一次")
        detail3 = await wait_turn_terminal(pod, session_id, turn3)
        assert detail3["resumed_from"] is None
        jobs = await get_jobs(pod, session_id, turn3)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]


# ---- 同模板槽位续接 ----


@pytest.mark.asyncio
async def test_resume_keeps_conversation_slot(podium_config, tmp_path) -> None:
    """同模板同步骤同 provider：接续沿用同一个对话槽位（agent 会话续接，
    记得自己上一轮说过与问过什么）。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "a": [{"texts": ["A 做完了"]}],
            "b": [
                {"texts": ["B 的输出"], "stop_reason": "cancelled"},
                {"texts": ["B 做完了"]},
            ],
            "c": [{"texts": ["C 做完了"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, SLOT_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn1 = await publish(pod, session_id, tmp_path, "slot-pipeline")
        await wait_turn_terminal(pod, session_id, turn1)
        turn2 = await publish(pod, session_id, tmp_path, "slot-pipeline", text="再来一次")
        await wait_turn_terminal(pod, session_id, turn2)
        jobs1 = await get_jobs(pod, session_id, turn1)
        jobs2 = await get_jobs(pod, session_id, turn2)
        b1 = next(job for job in jobs1 if job["step_id"] == "b")
        b2 = next(job for job in jobs2 if job["step_id"] == "b")
        # 同一槽位（步骤 id）→ 同一个 agent 会话
        assert b1["conversation"] == b2["conversation"] == "b"
        assert b1["agent_session_id"] == b2["agent_session_id"] == "sess_b"
        # binding 按槽位写回（store 直查：binding 无对外查询 API）
        assert await pod.store.get_binding(session_id, "fake", "b") == "sess_b"


# ---- append 产物链上连续累积 ----


@pytest.mark.asyncio
async def test_append_artifact_accumulates_on_chain(podium_config, tmp_path) -> None:
    """append 产物在接续链上连续累积（累积范围是本接续链内）。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "w": [
                {"texts": ["干了活\nVERDICT: 需修改"]},
                {"texts": ["又干了活\nVERDICT: 通过"]},
            ],
            "n": [{"exit_code": 2, "stderr": "检查崩了"}, {"texts": ["检查通过"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, APPEND_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn1 = await publish(pod, session_id, tmp_path, "append-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn1)
        assert detail["status"] == "failed"
        arts1 = await get_artifacts(pod, session_id, turn1)
        assert arts1["log"]["content"] == "干了活\nVERDICT: 需修改"
        # 接续：n 重跑后流程回到 w，append 在链上继续累积
        turn2 = await publish(pod, session_id, tmp_path, "append-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["resumed_from"] == turn1
        arts2 = await get_artifacts(pod, session_id, turn2)
        assert arts2["log"]["content"] == (
            "干了活\nVERDICT: 需修改\n\n---\n\n又干了活\nVERDICT: 通过"
        )
        # 上一环的产物原样保留（可查）
        arts1 = await get_artifacts(pod, session_id, turn1)
        assert arts1["log"]["content"] == "干了活\nVERDICT: 需修改"


# ---- P3 遗留：WS 断开期间提交答案 → 重连后补发 ----


@pytest.mark.asyncio
async def test_pause_answer_delivered_after_reconnect(podium_config, tmp_path) -> None:
    """WS 断开期间提交的回答不能丢：baton 重连后服务端补发，agent 继续执行。"""
    script_dir = tmp_path / "orch-scripts"
    resolve_dir = tmp_path / "resolves"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_disconnect_wait": 8,
                    "human_request_decision_timeout": 30,
                    "texts": ["拿到答案了"],
                }
            ],
            "next": [{"texts": ["做完了"]}],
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
        await create_template(pod, PAUSE_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        # 等 baton 断开 WS（fake baton 写标记文件）
        marker = resolve_dir / "ask.disconnected"
        for _ in range(200):
            if marker.exists():
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError("baton 未在预期时间内断开 WS")
        # 断线期间提交答案：提交成功，但命令送不出去（暂存在上下文里）
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"choice": "PostgreSQL", "text": "用 PostgreSQL"},
        )
        assert status == 202, body
        # 重连后补发：agent 收到答案并继续执行 → turn 正常收尾
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=40)
        assert detail["status"] == "completed"
        assert detail["response"] == "做完了"
        resolve_file = resolve_dir / "ask.resolve.json"
        assert resolve_file.exists()
        frame = json.loads(resolve_file.read_text(encoding="utf-8"))
        assert frame["cmd"] == "human_request_resolve"
        assert frame["action"] == "answer"
        assert frame["choice"] == "PostgreSQL"
        assert frame["text"] == "用 PostgreSQL"
        # 等待信息随 job 终态清空
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        assert jobs[0]["wait_kind"] is None
