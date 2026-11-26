"""End-to-end tests for pause waiting (WBS P3; design doc §4.4).

Coverage: API state assertions during the wait (turn running, job waiting_human + wait_kind
+ the full waiting_request), submitting an answer (choice validation, the submission returning
status=running, the answer passed through to the agent, the agent continuing), cancelling during the wait,
the wait timing out, a submission racing a cancel, the agent wrapping up by itself while waiting, and the
restart split by wait_kind (declared stays waiting, agent_question is marked incomplete).

The assertion style matches the orchestration e2e: turn terminal states / job sequences always go through the
HTTP API.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import aiohttp
import pytest

from conftest import create_template_for_test, make_session, running_podium

E2E_DIR = Path(__file__).parent
FAKE_BATON_WS = E2E_DIR / "fake_baton_ws.py"

QUESTION_REQUEST = {
    "request_id": "hr_1",
    "kind": "question",
    "title": "please confirm database type",
    "description": "PostgreSQL or MySQL",
    "options": ["PostgreSQL", "MySQL"],
}

MULTI_QUESTION_REQUEST = {
    "request_id": "hr_m1",
    "kind": "question",
    "title": "Tool AskUserQuestion requires user interaction",
    "description": "ocean forest oak dune?\n\nvisual violet sun iris fog reference lake snow birch hill update?",
    "options": [
        "brook meadow ash frost cancel",
        "flint fern hill flint interface cloud grove orchid pond stop",
        "render result dune rose frost dawn reference",
        "only record deviation list",
    ],
    "questions": [
        {
            "header": "teal vale lake leaf turn",
            "question": "ocean forest oak dune?",
            "options": [
                "brook meadow ash frost cancel",
                "flint fern hill flint interface cloud grove orchid pond stop",
            ],
        },
        {
            "header": "visual reference",
            "question": "visual violet sun iris fog reference lake snow birch hill update?",
            "options": [
                "render result dune rose frost dawn reference",
                "only record deviation list",
            ],
        },
    ],
}


SINGLE_WITH_QUESTIONS_REQUEST = {
    "request_id": "hr_s1",
    "kind": "question",
    "title": "Tool ExitPlanMode requires user interaction",
    "description": "Review this implementation plan.",
    "options": ["Approve"],
    "questions": [
        {
            "header": "",
            "question": "Review this implementation plan.",
            "options": ["Approve"],
        },
    ],
}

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

# The template for the step-level timeout: the ask step is cancelled at its 2-second
# deadline (v3: a job-level failure closes the turn mechanically — the declared
# routing must not rescue it; next stays unexecuted)
STEP_TIMEOUT_TEMPLATE = {
    **PAUSE_PIPELINE,
    "steps": {
        **PAUSE_PIPELINE["steps"],
        "ask": {**PAUSE_PIPELINE["steps"]["ask"], "timeout_seconds": 2},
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


async def publish(pod, session_id: str, workdir: Path, template: str) -> str:
    status, body = await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={
            "conductor_template": template,
            "text": "please pond birch cloud meadow task",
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


async def wait_job_status(
    pod, session_id: str, turn_id: str, status: str, timeout: float = 20.0
) -> dict:
    """Poll the job list until a job reaches the given status."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        jobs = await get_jobs(pod, session_id, turn_id)
        for job in jobs:
            if job["status"] == status:
                return job
        await asyncio.sleep(0.1)
    raise AssertionError(f"turn {turn_id} of job not in {timeout}s gold elm pine violet {status}")


async def wait_turn_terminal(pod, session_id: str, turn_id: str, timeout: float = 30.0) -> dict:
    """Poll the turn detail (HTTP API) until a terminal state; returns the detail."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        detail = await get_turn_detail(pod, session_id, turn_id)
        if detail["status"] not in ("pending", "running"):
            return detail
        await asyncio.sleep(0.1)
    raise AssertionError(f"turn {turn_id} not in {timeout}s reach a terminal state")


def write_scripts(script_dir: Path, scripts: dict[str, dict]) -> None:
    script_dir.mkdir(parents=True, exist_ok=True)
    for slot, spec in scripts.items():
        (script_dir / f"{slot}.json").write_text(
            json.dumps({"rounds": spec}, ensure_ascii=False), encoding="utf-8"
        )


@pytest.mark.asyncio
async def test_pause_wait_then_answer_continues(podium_config, tmp_path) -> None:
    """The pause full flow: the API state during the wait -> submitting the answer -> the answer passed through -> the
    agent continuing -> the job completing -> the flow advancing to the next step as usual.

    Assertions during the wait: the turn stays running (stop_reason is empty), the job is waiting_human with
    wait_kind and the full waiting_request, and the session is busy (a new turn is enqueued with 202 queued).
    """
    script_dir = tmp_path / "orch-scripts"
    resolve_dir = tmp_path / "resolves"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["received the answer"],
                }
            ],
            "next": [{"texts": ["continue completed"]}],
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
        # During the wait: the job enters waiting_human
        job = await wait_job_status(pod, session_id, turn_id, "waiting_human")
        assert job["step_id"] == "ask"
        assert job["wait_kind"] == "agent_question"
        # The question text and options are complete (the client renders the asking UI from them);
        # request_id rides along so the client can bind the wait to its record (Issue #226)
        assert job["waiting_request"] == {
            "request_id": "hr_1",
            "kind": "question",
            "title": "please confirm database type",
            "description": "PostgreSQL or MySQL",
            "options": ["PostgreSQL", "MySQL"],
        }
        # The turn stays running (waiting does not count as exiting), stop_reason is empty
        detail = await get_turn_detail(pod, session_id, turn_id)
        assert detail["status"] == "running"
        assert detail["stop_reason"] is None
        assert detail["wait_kind"] == "agent_question"
        assert detail["waiting_request"]["title"] == "please confirm database type"
        # The session is busy: starting a new turn enqueues instead (202 queued, §4.9 breaking change:
        # formerly 409); the queued item is withdrawn afterwards so this case only tracks the original orchestrated turn
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "pause-pipeline", "text": "x", "workdir": str(tmp_path)},
        )
        assert status == 202
        assert body["status"] == "queued"
        # Withdraw (204 has no response body; send a separate request to avoid JSON decoding)
        async with (
            aiohttp.ClientSession() as client,
            client.delete(
                f"{pod.base_url}/api/sessions/{session_id}/queue/{body['queue_id']}"
            ) as resp,
        ):
            assert resp.status == 204
        # Submitting the answer: a choice not among the options -> 400
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"choice": "SQLite"},
        )
        assert status == 400
        # Submitting the answer: a valid choice -> 202, and the job returns to running
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"choice": "PostgreSQL", "text": "use PostgreSQL"},
        )
        assert status == 202
        assert body["job_id"] == job["job_id"]
        assert body["status"] == "running"
        # A completed turn guarantees the fake baton has finished writing the decision.
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"
        # The answer is passed through to the agent (baton records the decision command)
        resolve_file = resolve_dir / "ask.resolve.json"
        frame = json.loads(resolve_file.read_text(encoding="utf-8"))
        assert frame["cmd"] == "human_request_resolve"
        assert frame["action"] == "answer"
        assert frame["choice"] == "PostgreSQL"
        assert frame["text"] == "use PostgreSQL"
        assert frame["request_id"] == "hr_1"
        # The agent continues -> the job completes -> the flow advances to the next step
        assert detail["response"] == "continue completed"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        assert [j["status"] for j in jobs] == ["completed", "completed"]
        # The answer is materialized as an origin=human message attributed to the ask job (Issue #120)
        status, msgs = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
        )
        assert status == 200
        assert [m["origin"] for m in msgs["items"]] == ["podium", "human", "agent", "agent"]


@pytest.mark.asyncio
async def test_pause_wait_then_decline_continues(podium_config, tmp_path) -> None:
    """The decline full flow: submitting {"decline": true} -> the decision passed through
    as action=decline (choice / text empty) -> the agent continuing -> the flow advancing
    as usual. This is the only path to reject e.g. a plan approval whose options offer no
    way out (a lone Approve)."""
    script_dir = tmp_path / "orch-scripts"
    resolve_dir = tmp_path / "resolves"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["was decline plum iris fern wind, blue wave cedar hill"],
                }
            ],
            "next": [{"texts": ["marsh grove pond wind"]}],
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
        job = await wait_job_status(pod, session_id, turn_id, "waiting_human")
        # Submitting the decline: 202, the job returns to running
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"decline": True},
        )
        assert status == 202
        assert body["job_id"] == job["job_id"]
        assert body["status"] == "running"
        # A completed turn guarantees the fake baton has finished writing the decision.
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"
        # The decision is passed through to the agent with the decline action (choice / text empty)
        resolve_file = resolve_dir / "ask.resolve.json"
        frame = json.loads(resolve_file.read_text(encoding="utf-8"))
        assert frame["cmd"] == "human_request_resolve"
        assert frame["action"] == "decline"
        assert frame["choice"] == ""
        assert frame["text"] == ""
        assert frame["request_id"] == "hr_1"
        # The agent continues after the rejection -> the flow advances to the next step
        assert detail["response"] == "marsh grove pond wind"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["status"] for j in jobs] == ["completed", "completed"]


@pytest.mark.asyncio
async def test_pause_wait_choice_validation_matrix(podium_config, tmp_path) -> None:
    """The submission validation matrix: choice blank / not among the options -> 400;
    a free-text answer (choice empty + text, Issue #69) passes through as-is."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["received the answer"],
                }
            ],
            "next": [{"texts": ["continue completed"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, PAUSE_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input"
        # both blank / choice not among the options -> 400
        for payload in ({}, {"choice": "  "}, {"choice": "SQLite"}, {"text": "   "}):
            status, _ = await http_json("POST", url, json=payload)
            assert status == 400, payload
        # free-text answer (choice empty + text non-empty): passes through as-is
        # (delivery is baton's per-provider routing, invisible here)
        status, body = await http_json(
            "POST", url, json={"text": "gold bay iris jade option, leaf lake grove coral"}
        )
        assert status == 202
        assert body["status"] == "running"
        # a duplicate submission -> 409 (the wait has already been lifted)
        status, _ = await http_json("POST", url, json={"text": "rain snow fern coral"})
        assert status == 409
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"


@pytest.mark.asyncio
async def test_pause_wait_multi_question_answers(podium_config, tmp_path) -> None:
    """The multi-question full flow: the waiting request carries the per-question list; the
    submit validates per question (count / membership / the legacy choice form rejected); the
    answers list reaches the resolve command; the agent continues."""
    script_dir = tmp_path / "orch-scripts"
    resolve_dir = tmp_path / "resolves"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": MULTI_QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["received the answer"],
                }
            ],
            "next": [{"texts": ["continue completed"]}],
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
        job = await wait_job_status(pod, session_id, turn_id, "waiting_human")
        # The waiting request keeps the per-question list (the client renders the grouped form from it)
        assert job["waiting_request"]["questions"] == MULTI_QUESTION_REQUEST["questions"]
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input"
        # The legacy choice form on a multi-question request -> 400 (zcode drops a bare
        # answer on multi-question requests; reject here with a clear message instead)
        status, _ = await http_json("POST", url, json={"choice": "brook meadow ash frost cancel"})
        assert status == 400
        # Wrong count / a foreign question's option / an overall text -> 400
        for payload in (
            {"answers": ["brook meadow ash frost cancel"]},
            {
                "answers": [
                    "brook meadow ash frost cancel",
                    "flint fern hill flint interface cloud grove orchid pond stop",
                ]
            },
            {
                "answers": [
                    "brook meadow ash frost cancel",
                    "only record deviation list",
                ],
                "text": "additional",
            },
            {"answers": ["brook meadow ash frost cancel", "  "]},
        ):
            status, _ = await http_json("POST", url, json=payload)
            assert status == 400, payload
        # A valid per-question submit -> 202 and the answers reach the resolve command.
        # The legacy plain-string form is normalized into per-question {choice, text}
        # objects (Issue #102); per-question free input joins through the text key
        status, body = await http_json(
            "POST",
            url,
            json={"answers": ["brook meadow ash frost cancel", "only record deviation list"]},
        )
        assert status == 202
        assert body["status"] == "running"
        # A completed turn guarantees the fake baton has finished writing the decision.
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"
        resolve_file = resolve_dir / "ask.resolve.json"
        frame = json.loads(resolve_file.read_text(encoding="utf-8"))
        assert frame["cmd"] == "human_request_resolve"
        assert frame["action"] == "answer"
        assert frame["choice"] == ""
        assert frame["text"] == ""
        assert frame["answers"] == [
            {"choice": "brook meadow ash frost cancel"},
            {"choice": "only record deviation list"},
        ]
        assert frame["request_id"] == "hr_m1"
        assert detail["response"] == "continue completed"


@pytest.mark.asyncio
async def test_pause_wait_single_question_with_questions_list(podium_config, tmp_path) -> None:
    """Test that pause wait single question with questions list."""
    script_dir = tmp_path / "orch-scripts"
    resolve_dir = tmp_path / "resolves"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": SINGLE_WITH_QUESTIONS_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["received the answer"],
                }
            ],
            "next": [{"texts": ["continue completed"]}],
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
        job = await wait_job_status(pod, session_id, turn_id, "waiting_human")
        # The waiting request keeps the 1-entry per-question list (the client renders

        assert job["waiting_request"]["questions"] == SINGLE_WITH_QUESTIONS_REQUEST["questions"]
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input"

        status, _ = await http_json("POST", url, json={"answers": ["Approve"]})
        assert status == 400

        status, body = await http_json("POST", url, json={"choice": "Approve"})
        assert status == 202
        assert body["status"] == "running"
        # A completed turn guarantees the fake baton has finished writing the decision.
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"
        resolve_file = resolve_dir / "ask.resolve.json"
        frame = json.loads(resolve_file.read_text(encoding="utf-8"))
        assert frame["cmd"] == "human_request_resolve"
        assert frame["action"] == "answer"
        assert frame["choice"] == "Approve"
        assert frame["text"] == ""
        assert "answers" not in frame
        assert frame["request_id"] == "hr_s1"
        assert detail["response"] == "continue completed"


@pytest.mark.asyncio
async def test_pause_wait_cancel(podium_config, tmp_path) -> None:
    """Cancel during the wait: cancel -> baton exits, and both the job and the turn end (no hang)."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["should not run"],
                }
            ],
            "next": [{"texts": ["should not run"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, PAUSE_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        status, _ = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        assert detail["status"] == "cancelled"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask"]
        # The waiting info is cleared with the job's terminal state
        assert jobs[0]["wait_kind"] is None
        assert jobs[0]["waiting_request"] is None


@pytest.mark.asyncio
async def test_pause_wait_turn_timeout(podium_config, tmp_path) -> None:
    """A turn-level timeout during the wait: advancement stops at the deadline, and the turn lands failed(turn_timeout)."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["should not run"],
                }
            ],
            "next": [{"texts": ["should not run"]}],
        },
    )
    podium_config = orch_config(podium_config)
    template = {**PAUSE_PIPELINE, "timeout_seconds": 2}
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, template)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        assert detail["status"] == "failed"
        assert detail["error_code"] == "turn_timeout"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask"]
        assert jobs[0]["wait_kind"] is None


@pytest.mark.asyncio
async def test_pause_wait_step_timeout(podium_config, tmp_path) -> None:
    """A step-level timeout during the wait: the process is terminated at the deadline, the job ends
    cancelled and the turn closes failed mechanically (v3: no status routing), without hanging."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["should not run"],
                }
            ],
            "next": [{"texts": ["should not run"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, STEP_TIMEOUT_TEMPLATE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        # Step timeout: the job ends cancelled, the turn closes failed mechanically (next stays unexecuted)
        assert detail["status"] == "failed"
        assert detail["error_code"] == "step_cancelled"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask"]
        assert jobs[0]["status"] == "cancelled"
        # The waiting info is cleared when the job ends
        assert jobs[0]["wait_kind"] is None
        assert jobs[0]["waiting_request"] is None


@pytest.mark.asyncio
async def test_pause_wait_step_timeout_with_slow_event_handling(
    podium_config, tmp_path, monkeypatch
) -> None:
    """A step-level timeout + slowed event handling: the job's terminal state is still cancelled, and the turn is
    still completed.

    What this guards is "the exit-code reconciliation must wait for baton's event stream to drain": baton reports
    turn_finished(cancelled) before exiting, and at the moment the process exit is observed, this event may still
    be queued for processing on the server. Without the wait-for-drain step, stop_reason would be read as empty
    and the exit code 0 would be judged incomplete (the job would not land cancelled but error).

    The slowing trick is injecting a controllable delay when the server processes the turn_finished event — the real
    race window is only a dozen milliseconds and cannot be caught without amplification.
    """
    from podium.internal import baton_ws

    original_apply_event = baton_ws._apply_event

    async def slow_apply_event(app, conn, ctx, message, inserted):
        if inserted and message.get("event") == "turn_finished":
            # Simulate a database write slowing down under a busy machine
            await asyncio.sleep(0.3)
        return await original_apply_event(app, conn, ctx, message, inserted)

    monkeypatch.setattr(baton_ws, "_apply_event", slow_apply_event)

    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["should not run"],
                }
            ],
            "next": [{"texts": ["should not run"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, STEP_TIMEOUT_TEMPLATE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        # The slowed event handling does not affect the reconciliation result: the job still lands cancelled
        assert detail["status"] == "failed"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask"]
        assert jobs[0]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_pause_wait_submit_and_cancel_concurrent(podium_config, tmp_path) -> None:
    """A submission racing a cancel: both outcomes are legal — no double settling, no hang."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["received the answer"],
                }
            ],
            "next": [{"texts": ["continue completed"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, PAUSE_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input"
        results = await asyncio.gather(
            http_json("POST", url, json={"choice": "PostgreSQL"}),
            http_json("POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"),
            return_exceptions=True,
        )
        statuses = sorted(result[0] for result in results if not isinstance(result, Exception))
        # The submission and the cancel each get a definite result (202 / 202), or one has already been beaten by the other (409)
        assert statuses[0] in (202, 409)
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        assert detail["status"] in ("completed", "cancelled")


@pytest.mark.asyncio
async def test_pause_wait_agent_finishes_by_itself(podium_config, tmp_path) -> None:
    """The agent wraps up by itself while waiting: turn_finished arrives first -> the wait is lifted and the job wraps up
    normally; a late submission returns 409 (the answer is not delivered again)."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_self_finish": True,
                    "texts": ["snow flint harbor sage"],
                }
            ],
            "next": [{"texts": ["continue completed"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, PAUSE_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        assert detail["status"] == "completed"
        assert detail["response"] == "continue completed"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        assert jobs[0]["wait_kind"] is None
        assert jobs[0]["waiting_request"] is None
        # A late submission -> 409 (the wait has already been lifted)
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"choice": "PostgreSQL"},
        )
        assert status == 409


@pytest.mark.asyncio
async def test_graceful_shutdown_lands_interrupted_state_and_boot_auto_continues(
    podium_config, tmp_path
) -> None:
    """Issue #231: a restart is not a user decision.

    A graceful shutdown while an agent_question wait is parked must leave
    exactly the data a hard kill + recovery would (turn and job incomplete +
    server_restarted, wait information cleared — never cancelled), and the
    next boot's startup auto-continue must pick the session up without anyone
    typing anything.
    """
    script_dir = tmp_path / "orch-scripts"
    resolve_dir = tmp_path / "resolves"
    write_scripts(
        script_dir,
        {
            # two entries: the auto-continue turn re-enters the entry step
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["received the answer"],
                },
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["received the answer"],
                },
            ],
            "next": [
                {"texts": ["continue completed"]},
                {"texts": ["continue completed"]},
            ],
        },
    )
    podium_config = orch_config(podium_config)
    spawn_env = {
        "ORCH_SCRIPT_DIR": str(script_dir),
        "ORCH_RESOLVE_DIR": str(resolve_dir),
    }
    async with running_podium(podium_config, spawn_env=spawn_env) as pod:
        await create_template(pod, PAUSE_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        # The server stops the way a restart stops it (SIGTERM path)
        await pod.turn_manager.shutdown_gracefully(timeout=5)
        detail = await get_turn_detail(pod, session_id, turn_id)
        assert detail["status"] == "incomplete"
        assert detail["error_code"] == "server_restarted"
        ask_job = next(
            job for job in await get_jobs(pod, session_id, turn_id) if job["step_id"] == "ask"
        )
        assert ask_job["status"] == "incomplete"
        assert ask_job["error_code"] == "server_restarted"
        assert ask_job["wait_kind"] is None
        assert ask_job["waiting_request"] is None
    # Second boot on the same home: the recovery selection covers the turn the
    # shutdown itself wrote (not only the ones the batch mark produces)
    async with running_podium(podium_config, spawn_env=spawn_env) as pod:
        started = await pod.turn_manager.auto_continue_restarted()
        assert started == 1
        row = await pod.store.get_last_turn(session_id)
        assert row["turn_id"] != turn_id
        assert "continue" in row["prompt_json"]
        assert row["template_name"] == "pause-pipeline"
