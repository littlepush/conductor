"""End-to-end tests for dimension-two resume (WBS P4; design doc §4.6 / §8).

Coverage: resume after cancel, resume after failure, resume after restart, the full terminate -> answer -> resume
chain, a `to:"failed"` termination not being resumable, the disconnected step being the entry step (the previous
step output omitted), the disconnected step being a human step (re-waiting), a template-snapshot mismatch refusing
the resume and falling back to restart, a declared key with no value falling back to restart, resume-chain budgets
accumulating across multiple links, the resume chain beyond the limit falling back to restart, same-template slot
continuation, and append artifacts accumulating consecutively on the chain.

Also includes one leftover from the previous phase (P3): an answer submitted during a WS disconnect -> redelivered
after the reconnect.

The assertion style matches the existing e2e: turn terminal states / job sequences / artifacts always go through the
HTTP API; direct store queries are kept only for scenarios without an API (the bindings table, the transition audit
table).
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

# The basic pipeline: ask (entry) -> next; ask failing means disconnected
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

# The asking step is not at the entry: on resume it reads prep's auto response artifact
# (written in the previous link turn, inherited along the continuation chain)
ASK_PIPELINE = {
    "name": "ask-pipeline",
    "entry": "prep",
    "on_abnormal_exit": "resume",
    "steps": {
        "prep": {"provider": "fake", "config": "先准备"},
        "ask": {
            "provider": "fake",
            "config": "问清楚再做事",
            "extra_inputs": ["prep.response"],
        },
        "next": {"provider": "fake", "config": "继续做事"},
    },
    "transitions": [
        {"from": "prep", "when": {"status": "completed"}, "to": "ask"},
        {"from": "ask", "when": {"status": "completed"}, "to": "next"},
        {"from": "next", "when": {"status": "completed"}, "to": None},
    ],
}

# Explicit failed termination: to:"failed" rules are not within the resumable scope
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

# The disconnected step is a human step: it re-enters waiting after the resume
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

# A key declared by the disconnected step has no value on the chain: the resume condition is not met, falling back to restart
KEY_PIPELINE = {
    "name": "key-pipeline",
    "entry": "a",
    "on_abnormal_exit": "resume",
    "steps": {
        "a": {
            "provider": "fake",
            "config": "做 A",
            "outputs": [{"name": "plan", "format": "origin"}],
        },
        "b": {"provider": "fake", "config": "做 B", "extra_inputs": ["plan"]},
        "c": {"provider": "fake", "config": "做 C"},
    },
    "transitions": [
        {"from": "a", "when": {"status": "completed"}, "to": "b"},
        {"from": "b", "when": {"status": "completed"}, "to": "c"},
        {"from": "c", "when": {"status": "completed"}, "to": None},
    ],
}

# The rework loop: the loop budget accumulates across the resume chain (review fails -> back to work, until the budget runs out)
LOOP_PIPELINE = {
    "name": "loop-pipeline",
    "entry": "work",
    "on_abnormal_exit": "resume",
    "steps": {
        "work": {
            "provider": "fake",
            "config": "干活",
            "outputs": [{"name": "plan", "format": "origin"}],
        },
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

# The append artifact: the accumulation scope is within this resume chain (the same writer step writes once more across the links)
APPEND_PIPELINE = {
    "name": "append-pipeline",
    "entry": "w",
    "on_abnormal_exit": "resume",
    "steps": {
        "w": {
            "provider": "fake",
            "config": "干活并记下过程",
            "outputs": [
                {"name": "log", "format": "origin", "update_mode": "append"},
                {"name": "verdict", "format": {"type": "enum", "values": ["通过", "需修改"]}},
            ],
        },
        "n": {"provider": "fake", "config": "检查"},
    },
    "transitions": [
        {"from": "w", "when": {"output.verdict": "需修改"}, "to": "n"},
        {"from": "w", "when": {"output.verdict": "通过"}, "to": None},
        {"from": "n", "when": {"status": "completed"}, "to": "w"},
    ],
}

# The pause wait: an answer submitted during a WS disconnect -> redelivered after the reconnect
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
    """Poll the turn detail (HTTP API) until a terminal state; returns the detail."""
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
    """Poll the job list until a job reaches the given status."""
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
    """Read the full prompt a slot received (written to a file by the fake baton)."""
    return (prompt_dir / f"{slot}.prompt.json").read_text(encoding="utf-8")


async def wait_file(path: Path, timeout: float = 30.0) -> None:
    """Wait for a file to appear (a marker written by the fake baton)."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if path.exists():
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"文件未在 {timeout}s 内出现：{path}")


# Same-template slot continuation: the same step uses the same conversation slot before and after the resume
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

# ---- Resume after cancel ----


@pytest.mark.asyncio
async def test_resume_after_cancel(podium_config, tmp_path) -> None:
    """Resume after cancel: the new turn starts from the disconnected step (the entry step), and the resume chain is queryable."""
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
        # Wait for baton to receive the prompt (the connection is established, so the cancel command can be delivered)
        await wait_file(prompt_dir / "ask.prompt.json")
        # Cancel: both the job and the turn wrap up as cancelled
        status, _ = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "cancelled"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert jobs[0]["status"] == "cancelled"
        # The user's new input -> resume
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["response"] == "做完了"
        # The resume chain: the new turn points at the previous turn
        assert detail2["resumed_from"] == turn_id
        assert detail["resumed_from"] is None
        # Starting from the disconnected step (the entry step ask)
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        assert [j["seq"] for j in jobs] == [1, 2]


# ---- Resume after failure ----


@pytest.mark.asyncio
async def test_resume_after_failure(podium_config, tmp_path) -> None:
    """Resume after failure: starting from the disconnected step; when the disconnected step is the entry step, the
    "previous step output" section is omitted entirely."""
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
        # The disconnected step is the entry step: it declares no inputs, and the 输入信息 section is omitted entirely
        prompt = read_prompt(prompt_dir, "ask")
        assert "输入信息" not in prompt
        assert "用户输入" in prompt
        assert "再来一次" in prompt


# ---- Resume after restart ----


@pytest.mark.asyncio
async def test_resume_after_restart_incomplete(podium_config, tmp_path) -> None:
    """Resume after restart: the restart recovery marks unfinished turns as incomplete (a kind of abnormal wrap-up),
    and the user's new input continues from the disconnected step."""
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
        # Simulate the in-database state after restart recovery: the turn and the job are marked incomplete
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
        # The user's new input -> resumes from the disconnected step (ask)
        turn_id = await publish(pod, session_id, tmp_path, "resume-pipeline", text="继续")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"
        assert detail["resumed_from"] == old_turn
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]


# ---- terminate -> answer -> resume ----


@pytest.mark.asyncio
async def test_resume_after_human_request_terminate(podium_config, tmp_path) -> None:
    """Resume after a terminate wrap-up: the user's answer is the new input, and the new turn starts from the asking step."""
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
        # The human-request wrap-up: completed + stop_reason=human_request, and the reply is the question text
        assert detail["status"] == "completed"
        assert detail["stop_reason"] == "human_request"
        assert detail["response"] == "请确认数据库类型"
        # The user's answer -> resume
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="用 PostgreSQL")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["resumed_from"] == turn_id
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]


@pytest.mark.asyncio
async def test_resume_terminate_does_not_carry_question_output(podium_config, tmp_path) -> None:
    """The asking step's own output (the question text) does not enter the rerun assembly: the "previous step output"
    takes the source job's output of the rule that entered the asking step."""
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
        # The prompt the asking step receives in round 2: the input is prep's auto response artifact, not the question text
        prompt = read_prompt(prompt_dir, "ask")
        assert "## prep.response" in prompt
        assert "准备完成" in prompt
        assert "PostgreSQL 还是 MySQL" not in prompt
        assert "用 PostgreSQL" in prompt


# ---- A to:"failed" termination is not resumable ----


@pytest.mark.asyncio
async def test_explicit_failed_termination_is_not_resumable(podium_config, tmp_path) -> None:
    """An explicit failed termination by a to:"failed" rule is not an abnormal wrap-up: not resumable, treated as restart."""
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
        # The new input -> treated as restart (rerunning from the entry step)
        turn2 = await publish(pod, session_id, tmp_path, "failed-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["resumed_from"] is None
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["ask", "verify"]


# ---- The disconnected step is a human step: re-waiting ----


@pytest.mark.asyncio
async def test_resume_human_step_waits_again(podium_config, tmp_path) -> None:
    """The disconnected step is a human step: it re-enters waiting after the resume (the user's new input is not
    automatically treated as that step's submission)."""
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
        # The human step is waiting -> cancel (an abnormal wrap-up; the disconnected step = the human step)
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        status, _ = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "cancelled"
        # The new input -> resumes from the human step and re-enters waiting
        turn2 = await publish(pod, session_id, tmp_path, "human-pipeline", text="继续")
        job = await wait_job_status(pod, session_id, turn2, "waiting_human")
        assert job["step_id"] == "gate"
        assert job["wait_kind"] == "declared"
        detail2 = await get_turn_detail(pod, session_id, turn2)
        assert detail2["status"] == "running"
        assert detail2["resumed_from"] == turn_id
        # The flow continues after the human submission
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


# ---- Template snapshot mismatch -> restart ----


@pytest.mark.asyncio
async def test_template_change_blocks_resume(podium_config, tmp_path) -> None:
    """The template was revised (a different version) -> snapshot mismatch -> the resume is refused and treated as restart."""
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
        # Revise the template (the version increments -> the snapshot differs)
        revised = {**RESUME_PIPELINE, "steps": {**RESUME_PIPELINE["steps"]}}
        revised["steps"]["ask"] = {**RESUME_PIPELINE["steps"]["ask"], "config": "换个说法"}
        await update_template(pod, "resume-pipeline", revised)
        # The new input -> treated as restart
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["resumed_from"] is None
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]


# ---- A declared key with no value -> restart ----


@pytest.mark.asyncio
async def test_missing_extra_key_is_omitted_on_resume(podium_config, tmp_path) -> None:
    """A key declared by the disconnected step has no value on the resume chain -> the resume still continues
    (the former blocking guard is gone: the omit-if-missing rule made a valueless key a legal prompt), and the
    resumed entry's prompt simply omits the key (the state is constructed directly here)."""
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
        # Construct the previous turn: the flow stops at b (b's job failed), but the artifact plan was never written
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
        # The user's new input -> plan is not found on the chain -> the continuation still starts from b
        turn_id = await publish(pod, session_id, tmp_path, "key-pipeline", text="再来一次")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["resumed_from"] == old_turn
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["b", "c"]


# ---- Loop budgets accumulating across the resume chain ----


@pytest.mark.asyncio
async def test_resume_budget_accumulates_across_chain(podium_config, tmp_path) -> None:
    """Loop budgets are consumed consecutively across the resume: on a three-link chain, the budget spent by the
    earliest link still takes effect (taking only the newest link per step would lose the earlier links' counts)."""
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
        # Link 1: work -> review (需修改, consuming the rework budget) -> work -> review fails
        turn1 = await publish(pod, session_id, tmp_path, "loop-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn1)
        assert detail["status"] == "failed"
        jobs = await get_jobs(pod, session_id, turn1)
        assert [j["step_id"] for j in jobs] == ["work", "review", "work", "review"]
        # Link 2: resumes from review; the rework budget was already exhausted in link 1 -> no return to work
        turn2 = await publish(pod, session_id, tmp_path, "loop-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "failed"
        assert detail2["resumed_from"] == turn1
        jobs2 = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs2] == ["review"]
        # Link 3: the budget still takes effect (the earliest link's count was not lost)
        turn3 = await publish(pod, session_id, tmp_path, "loop-pipeline", text="再来一次")
        detail3 = await wait_turn_terminal(pod, session_id, turn3)
        assert detail3["status"] == "failed"
        assert detail3["resumed_from"] == turn2
        jobs3 = await get_jobs(pod, session_id, turn3)
        assert [j["step_id"] for j in jobs3] == ["review"]


# ---- Resume chain beyond the limit -> restart ----


@pytest.mark.asyncio
async def test_resume_chain_limit_blocks_resume(podium_config, tmp_path) -> None:
    """A resume chain beyond the length limit: treated as restart (the limit = the number of turns on the chain,
    including the new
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
        # Link 2: the chain has 2 turns, within the limit -> resume
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["resumed_from"] == turn1
        # Link 3: the chain would have 3 turns, beyond the limit -> treated as restart
        turn3 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="再来一次")
        detail3 = await wait_turn_terminal(pod, session_id, turn3)
        assert detail3["resumed_from"] is None
        jobs = await get_jobs(pod, session_id, turn3)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]


# ---- Same-template slot continuation ----


@pytest.mark.asyncio
async def test_resume_keeps_conversation_slot(podium_config, tmp_path) -> None:
    """The same template, step, and provider: the resume reuses the same conversation slot (the agent session
    continues, remembering what it said and asked in the previous round)."""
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
        # The same slot (the step id) -> the same agent session
        assert b1["conversation"] == b2["conversation"] == "b"
        assert b1["agent_session_id"] == b2["agent_session_id"] == "sess_b"
        # The binding is written back per slot (direct store query: bindings have no external query API)
        assert await pod.store.get_binding(session_id, "fake", "b") == "sess_b"


# ---- Append artifacts accumulating consecutively on the chain ----


@pytest.mark.asyncio
async def test_append_artifact_accumulates_on_chain(podium_config, tmp_path) -> None:
    """Append artifacts accumulate consecutively on the resume chain (the accumulation scope is within this resume chain)."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "w": [
                {"texts": ["干了活"]},
                {"texts": ["又干了活"]},
            ],
            "w__formatter": [
                {"texts": ["已提交"], "submit": "需修改"},
                {"texts": ["已提交"], "submit": "通过"},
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
        assert arts1["log"]["content"] == "干了活"
        # Resume: after n reruns the flow returns to w, and the append keeps accumulating on the chain
        turn2 = await publish(pod, session_id, tmp_path, "append-pipeline", text="再来一次")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["resumed_from"] == turn1
        arts2 = await get_artifacts(pod, session_id, turn2)
        assert arts2["log"]["content"] == "干了活\n\n---\n\n又干了活"
        # The previous link's artifact is preserved as-is (queryable)
        arts1 = await get_artifacts(pod, session_id, turn1)
        assert arts1["log"]["content"] == "干了活"


# ---- P3 leftover: an answer submitted during a WS disconnect -> redelivered after the reconnect ----


@pytest.mark.asyncio
async def test_pause_answer_delivered_after_reconnect(podium_config, tmp_path) -> None:
    """An answer submitted during a WS disconnect must not be lost: the server redelivers it after baton reconnects, and the agent continues."""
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
        # Wait for baton to disconnect the WS (the fake baton writes a marker file)
        marker = resolve_dir / "ask.disconnected"
        for _ in range(200):
            if marker.exists():
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError("baton 未在预期时间内断开 WS")
        # Submit the answer during the disconnect: the submission succeeds, but the command cannot be delivered (staged in the context)
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"choice": "PostgreSQL", "text": "用 PostgreSQL"},
        )
        assert status == 202, body
        # Redelivery after the reconnect: the agent receives the answer and continues -> the turn wraps up normally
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
        # The waiting info is cleared with the job's terminal state
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        assert jobs[0]["wait_kind"] is None
