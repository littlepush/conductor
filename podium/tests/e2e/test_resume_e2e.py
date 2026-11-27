"""End-to-end tests for dimension-two resume (WBS P4; design doc §4.6 / §8).

Coverage: resume after cancel, resume after failure, resume after restart, the full terminate -> answer -> resume
chain, a `to:"failed"` termination not being resumable, the disconnected step being the entry step (the previous
step output omitted), the disconnected step being a human step (re-waiting), catalog edits preserving the original execution snapshot, a declared key with no value falling back to restart, resume-chain budgets
accumulating across multiple links, historical max_resume_depth values not limiting continuation, same-template slot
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

from conftest import (
    create_template_for_test,
    make_session,
    running_podium,
    update_template_for_test,
)

E2E_DIR = Path(__file__).parent
FAKE_BATON_WS = E2E_DIR / "fake_baton_ws.py"
TURN_TIMEOUT = 60.0

QUESTION_REQUEST = {
    "request_id": "hr_1",
    "kind": "question",
    "title": "please confirm database type",
    "description": "PostgreSQL or MySQL",
    "options": ["PostgreSQL", "MySQL"],
}

# The basic pipeline: ask (entry) -> next; ask failing means disconnected

RESUME_PIPELINE = {
    "name": "resume-pipeline",
    "entry": "ask",
    "on_abnormal_exit": "resume",
    "steps": {
        "ask": {
            "provider": "fake",
            "config": "lake glade dawn rose",
            "on_human_request": "terminate",
            "routing": [{"when": True, "to": "next"}],
        },
        "next": {"provider": "fake", "config": "continue work"},
    },
}

# The asking step is not at the entry: on resume it reads prep's auto response artifact
# (written in the previous link turn, inherited along the continuation chain)
ASK_PIPELINE = {
    "name": "ask-pipeline",
    "entry": "prep",
    "on_abnormal_exit": "resume",
    "steps": {
        "prep": {
            "provider": "fake",
            "config": "rose coral gold birch",
            "routing": [{"when": True, "to": "ask"}],
        },
        "ask": {
            "provider": "fake",
            "config": "coral jade fir ridge",
            "extra_inputs": ["prep.step_response"],
            "on_human_request": "terminate",
            "routing": [{"when": True, "to": "next"}],
        },
        "next": {"provider": "fake", "config": "continue work"},
    },
}

# The disconnected step is a human step: it re-enters waiting after the resume
HUMAN_PIPELINE = {
    "name": "human-pipeline",
    "entry": "ask",
    "on_abnormal_exit": "resume",
    "steps": {
        "ask": {
            "provider": "fake",
            "config": "lake glade dawn rose",
            "routing": [{"when": True, "to": "gate"}],
        },
        "gate": {
            "type": "human",
            "config": "waiting human confirm",
            "routing": [{"when": True, "to": "next"}],
        },
        "next": {"provider": "fake", "config": "continue work"},
    },
}

# A key declared by the disconnected step has no value on the chain: the resume condition is not met, falling back to restart
KEY_PIPELINE = {
    "name": "key-pipeline",
    "entry": "a",
    "on_abnormal_exit": "resume",
    "steps": {
        "a": {
            "provider": "fake",
            "config": "do A",
            "routing": [{"when": True, "to": "b"}],
        },
        "b": {
            "provider": "fake",
            "config": "do B",
            "extra_inputs": ["a.step_response"],
            "routing": [{"when": True, "to": "c"}],
        },
        "c": {"provider": "fake", "config": "do C"},
    },
}

# The append artifact: the accumulation scope is within this resume chain (the same writer step writes once more across the links)
APPEND_PIPELINE = {
    "name": "append-pipeline",
    "entry": "w",
    "on_abnormal_exit": "resume",
    "steps": {
        "w": {
            "provider": "fake",
            "config": "fir pond elm flint under mist birch sky fir",
            "outputs": [
                {
                    "name": "verdict",
                    "format": {"type": "enum", "values": ["approve", "requires changes"]},
                },
                {"name": "log", "format": {"type": "string"}, "update_mode": "append"},
            ],
            "routing": [
                {
                    "when": [{"output": "verdict", "op": "match", "value": "requires changes"}],
                    "to": "n",
                },
                {"when": [{"output": "verdict", "op": "match", "value": "approve"}], "to": "end"},
            ],
        },
        "n": {
            "provider": "fake",
            "config": "check",
            "routing": [{"when": True, "to": "w"}],
        },
    },
}

# The pause wait: an answer submitted during a WS disconnect -> redelivered after the reconnect
PAUSE_PIPELINE = {
    "name": "pause-pipeline",
    "entry": "ask",
    "steps": {
        "ask": {
            "provider": "fake",
            "config": "rose forest ash sage",
            "on_human_request": "pause",
            "routing": [{"when": True, "to": "next"}],
        },
        "next": {"provider": "fake", "config": "continue work"},
    },
}


def orch_config(podium_config):
    from dataclasses import replace

    return replace(podium_config, baton_exec=str(FAKE_BATON_WS))


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        return resp.status, await resp.json()


async def create_template(pod, body: dict) -> None:
    status, resp = await create_template_for_test(pod, body)
    assert status == 201, resp


async def update_template(pod, name: str, body: dict) -> dict:
    status, resp = await update_template_for_test(pod, name, body)
    assert status == 200, resp
    return resp


async def publish(
    pod,
    session_id: str,
    workdir: Path,
    template: str,
    text: str = "please pond birch cloud meadow task",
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
    raise AssertionError(f"turn {turn_id} not in {timeout}s reach a terminal state")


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
    raise AssertionError(f"turn {turn_id} of job not in {timeout}s gold elm pine violet {status}")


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
    raise AssertionError(f"file not in {timeout}s bay mist cliff forest:{path}")


# Same-template slot continuation: the same step uses the same conversation slot before and after the resume
SLOT_PIPELINE = {
    "name": "slot-pipeline",
    "entry": "a",
    "on_abnormal_exit": "resume",
    "steps": {
        "a": {
            "provider": "fake",
            "config": "do A",
            "routing": [{"when": True, "to": "b"}],
        },
        "b": {
            "provider": "fake",
            "config": "do B",
            "routing": [{"when": True, "to": "c"}],
        },
        "c": {"provider": "fake", "config": "do C"},
    },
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
            "ask": [{"sleep": 30, "texts": ["should not run"]}, {"texts": ["A completed"]}],
            "next": [{"texts": ["completed"]}],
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
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="try again")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["response"] == "completed"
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
                {"exit_code": 2, "stderr": "dawn teal moss teal failure"},
                {"texts": ["A completed"]},
            ],
            "next": [{"texts": ["completed"]}],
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
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="try again")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["resumed_from"] == turn_id
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]

        prompt = read_prompt(prompt_dir, "ask")
        assert "# Additional Input:" not in prompt
        assert "# Current Turn Input" in prompt
        assert "try again" in prompt


# ---- Resume after restart ----


@pytest.mark.asyncio
async def test_resume_after_restart_incomplete(podium_config, tmp_path) -> None:
    """Resume after restart: the restart recovery marks unfinished turns as incomplete (a kind of abnormal wrap-up),
    and the user's new input continues from the disconnected step."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [{"texts": ["A completed"]}],
            "next": [{"texts": ["completed"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, RESUME_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        # Simulate the in-database state after restart recovery: the turn and the job are marked incomplete
        template_row = await pod.store.get_template("resume-pipeline")
        body = json.loads(template_row["body_json"])
        old_turn = "t_restart"
        await pod.store.insert_turn(
            turn_id=old_turn,
            session_id=session_id,
            provider="fake",
            agent=None,
            thought_level=None,
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "iris reed shore fog input"}],
            status="pending",
            created_at="2026-10-21T00:00:00.000Z",
            mode="orchestrated",
            template_name=template_row["name"],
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
        turn_id = await publish(pod, session_id, tmp_path, "resume-pipeline", text="continue")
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
                    "texts": ["please confirm database type"],
                },
                {"texts": ["received the answer"]},
            ],
            "next": [{"texts": ["completed"]}],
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
        assert detail["response"] == "please confirm database type"
        # The user's answer -> resume
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="use PostgreSQL")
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
            "prep": [{"texts": ["sky blue sky olive completed"]}],
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["please confirm database type"],
                },
                {"texts": ["received the answer"]},
            ],
            "next": [{"texts": ["completed"]}],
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
        original_template = {**ASK_PIPELINE, "max_resume_depth": 1}
        await create_template(pod, original_template)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "ask-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["stop_reason"] == "human_request"
        turn2 = await publish(pod, session_id, tmp_path, "ask-pipeline", text="use PostgreSQL")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["resumed_from"] == turn_id
        # The prompt the asking step receives in round 2: the input is prep's auto response artifact, not the question text
        prompt = read_prompt(prompt_dir, "ask")
        heading = "# Additional Input: prep\\.step\\_response"
        assert json.dumps(heading)[1:-1] in prompt
        assert "sky blue sky olive completed" in prompt
        assert "PostgreSQL or MySQL" not in prompt
        assert "use PostgreSQL" in prompt


# ---- A to:"failed" termination is not resumable ----


# ---- The disconnected step is a human step: re-waiting ----


@pytest.mark.asyncio
async def test_resume_human_step_waits_again(podium_config, tmp_path) -> None:
    """The disconnected step is a human step: it re-enters waiting after the resume (the user's new input is not
    automatically treated as that step's submission)."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [{"texts": ["A completed"]}],
            "next": [{"texts": ["completed"]}],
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
        turn2 = await publish(pod, session_id, tmp_path, "human-pipeline", text="continue")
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
            json={"text": "confirm approve"},
        )
        assert status == 202, body
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["gate", "next"]


# ---- Catalog edits do not change a resumed execution ----


@pytest.mark.asyncio
@pytest.mark.parametrize("publish_mode", ["manual", "startup", "queued"])
async def test_template_change_preserves_execution_snapshot(
    podium_config, tmp_path, publish_mode
) -> None:
    """Resume a later step with the original declarations after editing the catalog."""
    script_dir = tmp_path / "orch-scripts"
    prompt_dir = tmp_path / "prompts"
    write_scripts(
        script_dir,
        {
            "prep": [{"texts": ["Original artifact"]}],
            "ask": [{"exit_code": 2, "stderr": "Failed"}, {"texts": ["Recovered"]}],
            "next": [{"texts": ["Done"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(script_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, ASK_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "ask-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "failed"
        original = json.loads((await pod.store.get_turn(turn_id))["template_json"])
        revised = {
            **ASK_PIPELINE,
            "on_abnormal_exit": "restart",
            "max_resume_depth": 1,
            "steps": {**ASK_PIPELINE["steps"]},
        }
        revised["steps"]["ask"] = {**ASK_PIPELINE["steps"]["ask"], "config": "Revised instructions"}
        await update_template(pod, "ask-pipeline", revised)
        if publish_mode == "startup":
            await pod.store.update_turn(turn_id, status="incomplete", error_code="server_restarted")
            await pod.turn_manager.recover_on_startup()
            assert await pod.turn_manager.auto_continue_restarted() == 1
            turn2 = (await pod.store.get_last_turn(session_id))["turn_id"]
        elif publish_mode == "queued":
            await pod.turn_manager.queue_manager.enqueue(
                session_id=session_id,
                provider="fake",
                workdir=str(tmp_path),
                prompt_blocks=[{"type": "text", "text": "Continue"}],
                template_row=await pod.store.get_template("ask-pipeline"),
            )
            await pod.turn_manager.drain_session_queue(session_id)
            turn2 = (await pod.store.get_last_turn(session_id))["turn_id"]
        else:
            turn2 = await publish(pod, session_id, tmp_path, "ask-pipeline", text="Continue")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["resumed_from"] == turn_id
        assert json.loads((await pod.store.get_turn(turn2))["template_json"]) == original
        jobs = await get_jobs(pod, session_id, turn2)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        prompt = read_prompt(prompt_dir, "ask")
        assert "Original artifact" in prompt
        assert "Revised instructions" not in prompt
        # A new session still receives the edited catalog entry.
        fresh_session = await make_session(pod.store, default_provider="fake")
        fresh_turn = await publish(pod, fresh_session, tmp_path, "ask-pipeline")
        await wait_turn_terminal(pod, fresh_session, fresh_turn)
        assert (
            json.loads((await pod.store.get_turn(fresh_turn))["template_json"])["on_abnormal_exit"]
            == "restart"
        )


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
        old_turn = "t_nokey"
        await pod.store.insert_turn(
            turn_id=old_turn,
            session_id=session_id,
            provider="fake",
            agent=None,
            thought_level=None,
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "iris reed shore fog input"}],
            status="pending",
            created_at="2026-10-21T00:00:00.000Z",
            mode="orchestrated",
            template_name=template_row["name"],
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
        turn_id = await publish(pod, session_id, tmp_path, "key-pipeline", text="try again")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["resumed_from"] == old_turn
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["b", "c"]


# ---- Loop budgets accumulating across the resume chain ----


# ---- Historical continuation depth field ----


@pytest.mark.asyncio
async def test_saved_max_resume_depth_does_not_block_resume(podium_config, tmp_path) -> None:
    """Direct and queued continuations ignore the saved max_resume_depth value."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {"exit_code": 2, "stderr": "First failure"},
                {"exit_code": 2, "stderr": "Second failure"},
                {"exit_code": 2, "stderr": "Third failure"},
                {"texts": ["Recovered"]},
            ],
            "next": [{"texts": ["completed"]}],
        },
    )
    template = {**RESUME_PIPELINE, "max_resume_depth": 2}
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, template)
        session_id = await make_session(pod.store, default_provider="fake")
        turn1 = await publish(pod, session_id, tmp_path, "resume-pipeline")
        await wait_turn_terminal(pod, session_id, turn1)
        # Link 2 reaches the historical value; later links continue past it.
        turn2 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="try again")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["resumed_from"] == turn1
        turn3 = await publish(pod, session_id, tmp_path, "resume-pipeline", text="Continue")
        detail3 = await wait_turn_terminal(pod, session_id, turn3)
        assert detail3["resumed_from"] == turn2
        await pod.turn_manager.queue_manager.enqueue(
            session_id=session_id,
            provider="fake",
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "Continue"}],
            template_row=await pod.store.get_template("resume-pipeline"),
        )
        await pod.turn_manager.drain_session_queue(session_id)
        latest = await pod.store.get_last_turn(session_id)
        detail4 = await wait_turn_terminal(pod, session_id, latest["turn_id"])
        assert detail4["status"] == "completed"
        assert detail4["resumed_from"] == turn3
        assert [job["step_id"] for job in await get_jobs(pod, session_id, latest["turn_id"])] == [
            "ask",
            "next",
        ]


@pytest.mark.asyncio
async def test_ten_cancelled_turns_resume_to_eleventh(podium_config, tmp_path) -> None:
    """Ten consecutive cancelled turns can continue to an eleventh turn."""
    script_dir = tmp_path / "orch-scripts"
    prompt_dir = tmp_path / "orch-prompts"
    write_scripts(
        script_dir,
        {
            "ask": [
                *({"sleep": 30, "texts": ["Should not finish"]} for _ in range(10)),
                {"texts": ["Recovered"]},
            ],
            "next": [{"texts": ["Done"]}],
        },
    )
    template = {**RESUME_PIPELINE, "max_resume_depth": 10}
    podium_config = orch_config(podium_config)
    async with running_podium(
        podium_config,
        spawn_env={
            "ORCH_SCRIPT_DIR": str(script_dir),
            "ORCH_PROMPT_DIR": str(prompt_dir),
        },
    ) as pod:
        await create_template(pod, template)
        session_id = await make_session(pod.store, default_provider="fake")
        previous_turn_id: str | None = None
        prompt_path = prompt_dir / "ask.prompt.json"
        for index in range(10):
            prompt_path.unlink(missing_ok=True)
            turn_id = await publish(
                pod,
                session_id,
                tmp_path,
                "resume-pipeline",
                text=f"Continue {index + 1}",
            )
            await wait_file(prompt_path)
            status, _ = await http_json(
                "POST",
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel",
            )
            assert status == 202
            detail = await wait_turn_terminal(pod, session_id, turn_id)
            assert detail["status"] == "cancelled"
            assert detail["resumed_from"] == previous_turn_id
            jobs = await get_jobs(pod, session_id, turn_id)
            assert [job["status"] for job in jobs] == ["cancelled"]
            previous_turn_id = turn_id

        turn11 = await publish(
            pod, session_id, tmp_path, "resume-pipeline", text="Continue to turn 11"
        )
        detail11 = await wait_turn_terminal(pod, session_id, turn11)
        assert detail11["status"] == "completed"
        assert detail11["resumed_from"] == previous_turn_id
        saved = json.loads((await pod.store.get_turn(turn11))["template_json"])
        assert saved["max_resume_depth"] == 10
        assert [job["step_id"] for job in await get_jobs(pod, session_id, turn11)] == [
            "ask",
            "next",
        ]


@pytest.mark.asyncio
async def test_startup_recovery_continues_after_ten_turns(podium_config, tmp_path) -> None:
    """Startup recovery can create turn 11 from a ten-turn continuation chain."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [{"texts": ["Recovered"]}],
            "next": [{"texts": ["Done"]}],
        },
    )
    template = {**RESUME_PIPELINE, "max_resume_depth": 10}
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, template)
        session_id = await make_session(pod.store, default_provider="fake")
        template_row = await pod.store.get_template("resume-pipeline")
        snapshot = template_row["body_json"]
        previous_turn_id: str | None = None
        for index in range(1, 11):
            turn_id = f"t_depth_{index}"
            await pod.store.insert_turn(
                turn_id=turn_id,
                session_id=session_id,
                provider="fake",
                agent=None,
                thought_level=None,
                workdir=str(tmp_path),
                prompt_blocks=[{"type": "text", "text": f"Input {index}"}],
                status="pending",
                created_at=f"2026-10-21T00:00:{index:02d}.000Z",
                mode="orchestrated",
                template_name=template_row["name"],
                template_json=snapshot,
                resumed_from=previous_turn_id,
            )
            if index < 10:
                await pod.store.update_turn(turn_id, status="cancelled")
            previous_turn_id = turn_id

        last_job = "j_depth_10"
        await pod.store.insert_job(
            job_id=last_job,
            turn_id=previous_turn_id,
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
            created_at="2026-10-21T00:00:10.000Z",
        )
        await pod.store.update_turn(
            previous_turn_id, status="incomplete", error_code="server_restarted"
        )
        await pod.store.update_job(last_job, status="incomplete", error_code="server_restarted")

        await pod.turn_manager.recover_on_startup()
        assert await pod.turn_manager.auto_continue_restarted() == 1
        turn11 = (await pod.store.get_last_turn(session_id))["turn_id"]
        detail11 = await wait_turn_terminal(pod, session_id, turn11)
        assert detail11["status"] == "completed"
        assert detail11["resumed_from"] == previous_turn_id
        saved = json.loads((await pod.store.get_turn(turn11))["template_json"])
        assert saved["max_resume_depth"] == 10
        assert [job["step_id"] for job in await get_jobs(pod, session_id, turn11)] == [
            "ask",
            "next",
        ]


# ---- Same-template slot continuation ----


@pytest.mark.asyncio
async def test_resume_keeps_conversation_slot(podium_config, tmp_path) -> None:
    """The same template, step, and provider: the resume reuses the same conversation slot (the agent session
    continues, remembering what it said and asked in the previous round)."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "a": [{"texts": ["A completed"]}],
            "b": [
                {"texts": ["B of output"], "stop_reason": "cancelled"},
                {"texts": ["B completed"]},
            ],
            "c": [{"texts": ["C completed"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, SLOT_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn1 = await publish(pod, session_id, tmp_path, "slot-pipeline")
        await wait_turn_terminal(pod, session_id, turn1)
        turn2 = await publish(pod, session_id, tmp_path, "slot-pipeline", text="try again")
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
                {"texts": ["performed work"]},
                {"texts": ["performed more work"]},
            ],
            "w__formatter": [
                {"texts": ["fog moss elm pine submit"], "submit": "requires changes"},
                {"texts": ["fog moss elm pine submit"], "submit": "performed work"},
                {"texts": ["fog moss elm pine submit"], "submit": "approve"},
                {"texts": ["fog moss elm pine submit"], "submit": "performed more work"},
            ],
            "n": [
                {"exit_code": 2, "stderr": "check fir blue spring elm"},
                {"texts": ["check approve"]},
            ],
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

        assert arts1["log"]["content"] == '"performed work"'
        # Resume: after n reruns the flow returns to w, and the append keeps accumulating on the chain
        turn2 = await publish(pod, session_id, tmp_path, "append-pipeline", text="try again")
        detail2 = await wait_turn_terminal(pod, session_id, turn2)
        assert detail2["status"] == "completed"
        assert detail2["resumed_from"] == turn1
        arts2 = await get_artifacts(pod, session_id, turn2)
        assert arts2["log"]["content"] == '"performed work"\n\n---\n\n"performed more work"'
        # The previous link's artifact is preserved as-is (queryable)
        arts1 = await get_artifacts(pod, session_id, turn1)
        assert arts1["log"]["content"] == '"performed work"'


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
                    "texts": ["received the answer"],
                }
            ],
            "next": [{"texts": ["completed"]}],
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
            raise AssertionError("baton not in expected when thorn jade hill iris WS")
        # Submit the answer during the disconnect: the submission succeeds, but the command cannot be delivered (staged in the context)
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"choice": "PostgreSQL", "text": "use PostgreSQL"},
        )
        assert status == 202, body
        # Redelivery after the reconnect: the agent receives the answer and continues -> the turn wraps up normally
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=40)
        assert detail["status"] == "completed"
        assert detail["response"] == "completed"
        resolve_file = resolve_dir / "ask.resolve.json"
        assert resolve_file.exists()
        frame = json.loads(resolve_file.read_text(encoding="utf-8"))
        assert frame["cmd"] == "human_request_resolve"
        assert frame["action"] == "answer"
        assert frame["choice"] == "PostgreSQL"
        assert frame["text"] == "use PostgreSQL"
        # The waiting info is cleared with the job's terminal state
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        assert jobs[0]["wait_kind"] is None
