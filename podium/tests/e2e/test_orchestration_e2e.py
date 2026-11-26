"""Orchestration end-to-end tests (WBS C4): the real baton process + the WS-controlled baton full chain.

Modeled on the design doc §8.3 dev-pipeline (archer -> clara_review (marker contract, rework loop) -> saber
(artifact + final_response)), published over HTTP -> real spawn -> the real /ws/baton channel -> aggregation /
attribution / reconciliation -> engine transition evaluation -> terminal state.

Assertion style (clara's suggestion 5): turn terminal states / job sequences / artifacts always go through the
HTTP API (the turn detail / jobs endpoint / artifacts endpoint); direct store queries are kept only for scenarios
without an API (the bindings table, the job_transitions audit table).

Coverage (§10 C4 / §13):
- Successful wrap-up: including one contract-driven rework loop (archer iterating twice), artifact writes,
  final_response taking the delivery report (instead of the intermediate review output), per-slot conversation
  bindings, message attribution; every step's script uses the same message_id prefix — faithfully reproducing the
  "same message_id across jobs" scenario (the schema v3 dedup-index regression, clara's suggestion 1b);
- Failed termination: a verify-style step's otherwise -> to=failed (terminated);
- Cancel: the cancel API hits an in-flight orchestrated turn -> turn cancelled, reply empty;
- Timeout: the template's timeout_seconds fires -> failed(turn_timeout).
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import aiohttp
import pytest

from baton.usage import TOKEN_KEYS, USAGE_STATUS_COMPLETE, build_usage_v2
from conftest import create_template_for_test, make_session, running_podium
from podium.config import Config

E2E_DIR = Path(__file__).parent
FAKE_BATON_WS = E2E_DIR / "fake_baton_ws.py"
TURN_TIMEOUT = 60.0

DEV_PIPELINE = {
    "name": "dev-pipeline",
    "entry": "archer",
    "final_response": {"artifact": "saber.step_response"},
    "steps": {
        "archer": {
            "provider": "fake",
            "config": "please completed forest fern pond sun",
            "routing": [{"when": True, "to": "clara_review"}],
        },
        "clara_review": {
            "provider": "fake",
            "extra_inputs": ["archer.step_response"],
            "config": "please oak spring cedar dawn",
            "outputs": [
                {
                    "name": "verdict",
                    "format": {"type": "enum", "values": ["approve", "requires changes"]},
                }
            ],
            "routing": [
                {
                    "when": [{"output": "verdict", "op": "match", "value": "requires changes"}],
                    "to": "archer",
                },
                {
                    "when": [{"output": "verdict", "op": "match", "value": "approve"}],
                    "to": "saber",
                },
            ],
        },
        "saber": {
            "provider": "fake",
            "config": "please completed delivery",
        },
    },
}

VERIFY_PIPELINE = {
    "name": "verify-pipeline",
    "entry": "build",
    "steps": {
        "build": {
            "provider": "fake",
            "config": "build",
            "routing": [{"when": True, "to": "verify"}],
        },
        "verify": {
            "provider": "fake",
            "config": "final validate",
            "outputs": [
                {
                    "name": "verdict",
                    "format": {
                        "type": "enum",
                        "values": ["approve", "moss vale linden ash approve"],
                    },
                }
            ],
            "routing": [
                {
                    "when": [{"output": "verdict", "op": "match", "value": "approve"}],
                    "to": "end",
                },
                {
                    "when": [
                        {
                            "output": "verdict",
                            "op": "match",
                            "value": "moss vale linden ash approve",
                        }
                    ],
                    "to": "end",
                },
            ],
        },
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


def write_scripts(script_dir: Path, scripts: dict[str, dict]) -> None:
    script_dir.mkdir(parents=True, exist_ok=True)
    for slot, spec in scripts.items():
        (script_dir / f"{slot}.json").write_text(
            json.dumps({"rounds": spec}, ensure_ascii=False), encoding="utf-8"
        )


# ---- Successful wrap-up (including a contract-driven rework loop) ----


@pytest.mark.asyncio
async def test_dev_pipeline_full_success_with_rework(podium_config, tmp_path) -> None:
    """Test that dev pipeline full success with rework."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "archer": [
                {
                    "texts": ["plan v1"],
                    "usage": canonical_usage(input_tokens=10),
                    "message_id_prefix": "same-msg-",
                },
                {
                    "texts": ["plan v2 revision"],
                    "usage": canonical_usage(input_tokens=8),
                    "message_id_prefix": "same-msg-",
                },
            ],
            "clara_review": [
                {
                    "texts": ["review: requires changes"],
                    "usage": canonical_usage(input_tokens=6),
                    "message_id_prefix": "same-msg-",
                },
                {
                    "texts": ["review: approve"],
                    "usage": canonical_usage(input_tokens=4),
                    "message_id_prefix": "same-msg-",
                },
            ],
            "clara_review__formatter": [
                {
                    "texts": ["fog moss elm pine submit"],
                    "submit": "requires changes",
                    "usage": canonical_usage(),
                },
                {
                    "texts": ["fog moss elm pine submit"],
                    "submit": "approve",
                    "usage": canonical_usage(),
                },
            ],
            "saber": [
                {
                    "texts": ["full delivery report"],
                    "usage": canonical_usage(input_tokens=3),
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
        # Successful wrap-up; final_response = saber's built-in response entry (not the intermediate review output)
        assert detail["status"] == "completed"
        assert detail["response"] == "full delivery report"
        assert detail["mode"] == "orchestrated"
        # The job sequence (HTTP endpoint): archer iterates twice (rework), clara iterates twice, saber once
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [
            (j["step_id"], j["iteration"], j["status"]) for j in jobs if j["kind"] == "step"
        ] == [
            ("archer", 1, "completed"),
            ("clara_review", 1, "completed"),
            ("archer", 2, "completed"),
            ("clara_review", 2, "completed"),
            ("saber", 1, "completed"),
        ]
        # The conversation slot = the step id (each step continues independently)
        assert [j["conversation"] for j in jobs if j["kind"] == "step"] == [
            "archer",
            "clara_review",
            "archer",
            "clara_review",
            "saber",
        ]
        # The usage aggregation = accumulated across the jobs
        assert detail["usage"]["total_tokens"] == 10 + 8 + 6 + 4 + 3
        # The artifacts (HTTP endpoint): archer's built-in entry is the latest round; saber's entry carries the report
        status, arts = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts"
        )
        by_name = {a["name"]: a for a in arts["items"]}
        assert by_name["archer.step_response"]["content"] == "plan v2 revision"
        assert by_name["saber.step_response"]["content"] == "full delivery report"
        # Messages attributed by job (direct store query: the messages API does not distinguish jobs; attribution is jobs semantics)
        archer2 = [j for j in jobs if j["kind"] == "step"][2]
        msgs = await pod.store.list_job_messages(turn_id, archer2["job_id"], role="assistant")
        assert msgs[0]["content_text"] == "plan v2 revision"
        # The binding is written back per slot (direct store query: bindings have no external query API)
        for slot in ("archer", "clara_review", "saber"):
            assert await pod.store.get_binding(session_id, "fake", slot) == f"sess_{slot}"
        # The transition audit (direct store query: the audit table has no API) — 5 evaluations including one rework jump
        async with pod.store._conn.execute(  # noqa: SLF001 - test direct access to the audit table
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


# ---- Failed termination ----


@pytest.mark.asyncio
async def test_verify_business_termination_completes(podium_config, tmp_path) -> None:
    """Test that verify business termination completes."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "build": [{"texts": ["build completed"]}],
            "verify": [{"texts": ["cliff bay rose lake approve"]}],
            "verify__formatter": [
                {"texts": ["fog moss elm pine submit"], "submit": "moss vale linden ash approve"}
            ],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, VERIFY_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "verify-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"
        assert detail["error_code"] is None


# ---- Cancel propagation ----


@pytest.mark.parametrize("force_sigterm", [False, True])
@pytest.mark.asyncio
async def test_cancel_orchestrated_turn_e2e(
    podium_config,
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
    force_sigterm: bool,
) -> None:
    """The cancel API hits an in-flight orchestrated turn: the current job is cancelled, and the turn's terminal state is cancelled."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "archer": [{"texts": ["sun brook brook ash"], "sleep": 30}],
            "clara_review": [{"texts": ["review", "VERDICT: approve"]}],
            "saber": [{"texts": ["delivery"]}],
        },
    )
    podium_config = orch_config(podium_config)
    spawn_env = {"ORCH_SCRIPT_DIR": str(script_dir)}
    if force_sigterm:
        spawn_env["ORCH_RAW_SIGNALS"] = "1"
    async with running_podium(podium_config, spawn_env=spawn_env) as pod:
        await create_template(pod, DEV_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "dev-pipeline")

        deadline = asyncio.get_running_loop().time() + 10
        while True:
            jobs = await get_jobs(pod, session_id, turn_id)
            if jobs and jobs[0]["status"] == "running":
                break
            assert asyncio.get_running_loop().time() < deadline, (
                f"archer of job stone ocean fir mist running(last={jobs})"
            )
            await asyncio.sleep(0.1)
        if force_sigterm:
            monkeypatch.setattr(pod.turn_manager, "cancel_turn", AsyncMock(return_value=False))
        status, body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "cancelled"
        assert detail["response"] is None
        # The current job (archer) is the last one; no later steps (asserted via the jobs endpoint)
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["archer"]
        # A delivered command ends with a cancelled event. A raw signal leaves
        # the result incomplete; a handled signal may report cancellation first.
        if force_sigterm:
            assert body["cancel_via"] == "sigterm"
            assert jobs[0]["status"] == "incomplete"
        elif body["cancel_via"] == "command":
            assert jobs[0]["status"] == "cancelled"
        else:
            assert jobs[0]["status"] in {"cancelled", "incomplete"}


@pytest.mark.asyncio
async def test_step_timeout_cancels_job_without_trying_next_provider(
    podium_config: Config, tmp_path: Path
) -> None:
    """A step deadline cancels a real subprocess and does not switch providers."""
    script_dir = tmp_path / "step-timeout-scripts"
    write_scripts(script_dir, {"archer": [{"texts": ["working"], "sleep": 30}]})
    template = {
        "name": "step-timeout",
        "entry": "archer",
        "steps": {
            "archer": {
                "providers": [{"provider": "fake"}, {"provider": "second"}],
                "config": "Run until stopped",
                "timeout_seconds": 0.2,
            }
        },
    }
    async with running_podium(
        orch_config(podium_config), spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}
    ) as pod:
        await create_template(pod, template)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "step-timeout")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "failed"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [(job["provider"], job["status"]) for job in jobs] == [("fake", "cancelled")]


# ---- Turn-level timeout ----


@pytest.mark.asyncio
async def test_turn_timeout_e2e(podium_config, tmp_path) -> None:
    """The template's timeout_seconds fires: advancement stops, and the turn lands failed(turn_timeout)."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "archer": [{"texts": ["sun brook brook ash"], "sleep": 30}],
            "clara_review": [{"texts": ["review", "VERDICT: approve"]}],
            "saber": [{"texts": ["delivery"]}],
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
        # The later steps (clara_review / saber) do not execute
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["archer"]


# ---- Human request (initiated by the agent, terminate wrap-up) ----

QUESTION_PIPELINE = {
    "name": "question-pipeline",
    "entry": "ask",
    "final_response": {"artifact": "ask.step_response"},
    "steps": {
        "ask": {
            "provider": "fake",
            "config": "please first confirm database type",
            "on_human_request": "terminate",
            "routing": [{"when": True, "to": "next"}],
        },
        "next": {"provider": "fake", "config": "continue work"},
    },
}

QUESTION_REQUEST = {
    "request_id": "hr_1",
    "kind": "question",
    "title": "please confirm database type",
    "description": "PostgreSQL or MySQL",
    "options": ["PostgreSQL", "MySQL"],
}


@pytest.mark.asyncio
async def test_human_request_terminate_delivers_question(podium_config, tmp_path) -> None:
    """An agent-initiated human request (terminate): the turn wraps up as completed +
    stop_reason=human_request (no error code), and the reply = the question text; even with final_response
    configured, the question is delivered instead of the artifact; the flow stops at the asking step."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            # The agent produced no output after receiving the terminate error code (observed: opencode's behavior)
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "texts": [],
                    "stop_reason": "cancelled",
                }
            ],
            "next": [{"texts": ["should not run"]}],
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
        # The reply = the question text (composed from the title and body in the event)
        assert detail["response"] == "please confirm database type\nPostgreSQL or MySQL"
        # The flow stops at the asking step: later steps do not execute
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["ask"]
        # The asking step did not achieve its goal, so only the turn's built-in
        # original requirement exists and no step output is written.
        status, arts = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts"
        )
        assert [item["name"] for item in arts["items"]] == ["OriginalRequirement"]


@pytest.mark.asyncio
async def test_human_request_terminate_keeps_agent_reply_with_question(
    podium_config, tmp_path
) -> None:
    """The agent wrote the question into its own final reply -> the reply is that text verbatim (no composition)."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "texts": ["pond pond mist meadow:PostgreSQL or MySQL, please confirm"],
                    "stop_reason": "end_turn",
                }
            ],
            "next": [{"texts": ["should not run"]}],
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
        assert detail["response"] == "pond pond mist meadow:PostgreSQL or MySQL, please confirm"


@pytest.mark.asyncio
async def test_cancel_while_human_request_pending_exits_baton(podium_config, tmp_path) -> None:
    """Cancel while suspended: the decision was delivered but the cancel arrives before the agent wraps up -> baton
    exits and the turn wraps up as cancelled (no hang)."""
    script_dir = tmp_path / "orch-scripts"
    resolve_dir = tmp_path / "resolves"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "texts": [],
                    # Still waiting without wrapping up after the decision was delivered (waiting for the cancel)
                    "human_request_wait": 30,
                }
            ],
            "next": [{"texts": ["should not run"]}],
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
        # Wait for the decision to be delivered (recorded on disk by baton) — at this moment baton is stuck in the waiting-to-wrap-up state
        resolve_file = resolve_dir / "ask.resolve.json"
        for _ in range(100):
            if resolve_file.exists():
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError("reed birch sand wood baton")
        status, body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        # baton exits and the turn wraps up as cancelled (if it does not arrive within 15s, it is hung)
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=15)
        assert detail["status"] == "cancelled"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["ask"]
        assert jobs[0]["status"] == "cancelled"


# ---- C5: human + judge-step combination routing (free text -> judge-step contract -> branch) ----
HUMAN_JUDGE_PIPELINE = {
    "name": "human-judge",
    "entry": "note",
    "steps": {
        "note": {
            "type": "human",
            "config": "please state the request",
            "routing": [{"when": True, "to": "judge"}],
        },
        "judge": {
            "provider": "fake",
            "config": "please orchid shore moon fern automatic handle",
            "outputs": [
                {
                    "name": "verdict",
                    "format": {"type": "enum", "values": ["approve", "requires changes"]},
                }
            ],
            "routing": [
                {
                    "when": [{"output": "verdict", "op": "match", "value": "requires changes"}],
                    "to": "fix",
                },
                {
                    "when": [{"output": "verdict", "op": "match", "value": "approve"}],
                    "to": "end",
                },
            ],
        },
        "fix": {"provider": "fake", "config": "please fix"},
    },
}


@pytest.mark.asyncio
async def test_human_node_with_judge_step_e2e(podium_config, tmp_path) -> None:
    """Test that human node with judge step e2e."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "judge": [{"texts": ["determine: requires changes"]}],
            "judge__formatter": [
                {"texts": ["fog moss elm pine submit"], "submit": "requires changes"}
            ],
            "fix": [{"texts": ["fix completed"]}],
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
                "text": "please mist mist bay wind request",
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
            raise AssertionError("human job stone ocean fir mist waiting_human")
        print("REACH waiting", flush=True)
        row = (await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"))[
            1
        ]
        assert row["status"] == "running"
        # The human submission (free text, no verdict — note declares no contract)
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"text": "please fix login willow plum glade maple"},
        )
        assert status == 202
        print("REACH submitted", flush=True)
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        print("REACH terminal", detail["status"], detail["error_code"], flush=True)
        assert detail["status"] == "completed"
        assert detail["response"] == "fix completed"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [(j["step_id"], j["status"]) for j in jobs if j["kind"] == "step"] == [
            ("note", "completed"),
            ("judge", "completed"),
            ("fix", "completed"),
        ]
        # The judge step continues via the slot binding (direct store query: bindings have no external query API)
        assert await pod.store.get_binding(session_id, "fake", "judge") == "sess_judge"


# ---- Usage key-level aggregation (W7 / T8): including the same-job rerun accumulation path of the formatter ----

FMT_PIPELINE = {
    "name": "fmt-pipeline",
    "entry": "writer",
    "final_response": {"artifact": "doc"},
    "steps": {
        "writer": {
            "provider": "fake",
            "config": "please iris plum cloud river",
            "outputs": [{"name": "doc", "format": {"type": "string", "max_length": 1000}}],
        }
    },
}


def canonical_usage(*, input_tokens: int = 0, output_tokens: int = 0) -> dict:
    """Build complete usage for the controlled Baton process."""

    return build_usage_v2(
        {
            key: input_tokens
            if key == "input_tokens"
            else output_tokens
            if key == "output_tokens"
            else 0
            for key in TOKEN_KEYS
        },
        status=USAGE_STATUS_COMPLETE,
        error=None,
    )


@pytest.mark.asyncio
async def test_usage_aggregation_includes_formatter_retry(podium_config, tmp_path) -> None:
    """Formatter reruns merge into one job before the task total is written."""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "writer": [
                {
                    "texts": ["full report"],
                    "usage": canonical_usage(input_tokens=1000, output_tokens=500),
                }
            ],
            "writer__formatter": [
                {
                    "texts": ["forest sun meadow brook submit"],
                    "usage": canonical_usage(input_tokens=200, output_tokens=100),
                    "submit": None,
                },
                {
                    "texts": ["fog moss elm pine submit"],
                    "usage": canonical_usage(input_tokens=300, output_tokens=150),
                    "submit": "format after teal brook bay sage",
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
        if detail["status"] != "completed":
            import sys as _sys

            print(
                "DBG",
                detail.get("error_code"),
                (detail.get("error_message") or "")[:130],
                file=_sys.stderr,
            )
        assert detail["status"] == "completed"

        jobs = await get_jobs(pod, session_id, turn_id)
        assert [(j["step_id"], j["kind"], j["format_retry_count"]) for j in jobs] == [
            ("writer", "step", 0),
            ("writer", "formatter", 1),
        ]
        step_job, formatter_job = jobs
        assert step_job["usage"] == canonical_usage(input_tokens=1000, output_tokens=500)
        assert formatter_job["usage"] == canonical_usage(input_tokens=500, output_tokens=250)
        assert detail["usage"] == canonical_usage(input_tokens=1500, output_tokens=750)
