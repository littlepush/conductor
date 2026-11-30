"""human-input submission endpoint and recovery chain tests (WBS C5; §4.10.2 / §4.10.3).

Coverage: submission validation matrix (the either-or body of Issue #204 —
an enum step takes only {verdict} (required, ∈ enum, text rejected) while a
no-enum step takes only {text} (required, verdict rejected) / 409 in three
states), the submission flow (materialized message / contract value /
transition), the startup-recovery exception (waiting_human stays
waiting, the turn stays running, and submission after a restart resumes to
completion), and the two-phase human form (input_prompts: an
input pick keeps the same job waiting for the follow-up text; step_response
takes the text).
"""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from conftest import call_mcp_tool, create_template_for_test, make_session, running_podium
from podium.conductor.engine import Engine
from podium.deep_json import dumps_deep, loads_deep
from podium.store import Store

GATE_TEMPLATE = {
    "name": "gate-api",
    "entry": "gate",
    "steps": {
        "gate": {
            "type": "human",
            "config": "waiting human confirm",
            "outputs": [
                {"name": "verdict", "format": {"type": "enum", "values": ["approve", "reject"]}}
            ],
            "routing": [
                {"when": [{"output": "verdict", "op": "match", "value": "approve"}], "to": "done"},
                {"when": "otherwise", "to": "end"},
            ],
        },
        "done": {"provider": "fake", "config": "finalize"},
    },
}

FREE_TEMPLATE = {
    "name": "free-api",
    "entry": "note",
    "steps": {"note": {"type": "human", "config": "state the request"}},
}

SUB_TEMPLATE_GATE = {
    "name": "sub-template-gate",
    "entry": "gate",
    "steps": {
        "gate": {
            "type": "human",
            "config": "choose the outcome",
            "input_prompts": {"reject": "explain the rejection"},
            "outputs": [
                {"name": "verdict", "format": {"type": "enum", "values": ["accept", "reject"]}}
            ],
            "routing": [{"when": True, "to": "end"}],
        }
    },
}

SUB_TEMPLATE_PARENT = {
    "name": "sub-template-parent",
    "entry": "review",
    "steps": {
        "review": {
            "type": "sub_template",
            "template_ref": "sub-template-gate",
            "routing": [{"when": True, "to": "end"}],
        }
    },
}

# The two-phase human form: picking a value with an input prompt keeps
# the same job waiting for the follow-up text; the plain pick completes at once.
TWO_PHASE_TEMPLATE = {
    "name": "two-phase-api",
    "entry": "confirm",
    "steps": {
        "confirm": {
            "type": "human",
            "config": "please confirm plan",
            "input_prompts": {"reject": "please additional reject feedback"},
            "outputs": [
                {"name": "verdict", "format": {"type": "enum", "values": ["approve", "reject"]}}
            ],
            "routing": [
                {"when": [{"output": "verdict", "op": "match", "value": "reject"}], "to": "fix"},
                {"when": [{"output": "verdict", "op": "match", "value": "approve"}], "to": "end"},
            ],
        },
        "fix": {"provider": "fake", "config": "frost grove linden rain"},
    },
}

DUAL_HUMAN_TEMPLATE = {
    "name": "dual-human",
    "entry": "brief",
    "final_response": {"artifact": "join.step_response"},
    "steps": {
        "brief": {
            "provider": "fake",
            "config": "task wood meadow fog orchid",
            "mode": "parallel",
            "routing": [{"when": True, "to": ["ask1", "ask2"]}],
        },
        "ask1": {
            "type": "human",
            "config": "confirm one",
            "outputs": [
                {"name": "v1", "format": {"type": "enum", "values": ["approve", "reject"]}}
            ],
            "routing": [
                {"when": [{"output": "v1", "op": "match", "value": "approve"}], "to": "join"},
                {"when": [{"output": "v1", "op": "match", "value": "reject"}], "to": "join"},
            ],
        },
        "ask2": {
            "type": "human",
            "config": "confirm two",
            "outputs": [
                {"name": "v2", "format": {"type": "enum", "values": ["approve", "reject"]}}
            ],
            "routing": [
                {"when": [{"output": "v2", "op": "match", "value": "approve"}], "to": "join"},
                {"when": [{"output": "v2", "op": "match", "value": "reject"}], "to": "join"},
            ],
        },
        "join": {
            "provider": "fake",
            "config": "summary",
        },
    },
}


class FrameCollector:
    """Frame Collector."""

    def __init__(self) -> None:
        self.frames: list[dict] = []

    def enqueue(self, frame: dict) -> bool:
        self.frames.append(frame)
        return True

    def on_overflow(self) -> None:
        return None


class ScriptRunner:
    """Stand-in for agent steps: the done step outputs a fixed text (the real-spawn scenario uses the fake agent)."""

    def __init__(self, real, store: Store):
        self.real = real
        self.store = store

    async def run_job(self, ctx, *, retry_decider=None):
        if ctx.job_id is not None:
            await self.store.update_job(ctx.job_id, status="running", started_at=ctx.created_at)
            await self.real._publish_job_frame(ctx)  # noqa: SLF001
        text = "finalize completed"
        if ctx.job_id is not None:
            await self.store.insert_message(
                turn_id=ctx.turn_id,
                session_id=ctx.session_id,
                message_id=f"m_{ctx.job_id}",
                role="assistant",
                origin="agent",
                content_blocks=[{"type": "text", "text": text}],
                content_text=text,
                started_at=ctx.created_at,
                ended_at=ctx.created_at,
                job_id=ctx.job_id,
            )
            await self.store.update_job(ctx.job_id, status="completed", finished_at=ctx.created_at)
            await self.real._publish_job_frame(ctx)  # noqa: SLF001
        from podium.conductor.jobs import JobOutcome

        return JobOutcome(status="completed")


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        return resp.status, await resp.json()


async def create_template(pod, body: dict) -> None:
    status, _ = await create_template_for_test(pod, body)
    assert status == 201


async def wait_turn(pod, turn_id: str) -> dict:
    for _ in range(200):
        row = await pod.store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.05)
    raise AssertionError("the turn did not reach a terminal state in time")


async def wait_waiting(pod, turn_id: str) -> dict:
    for _ in range(200):
        job = await pod.store.get_waiting_human_job(turn_id)
        if job is not None:
            return job
        await asyncio.sleep(0.05)
    raise AssertionError("the human job did not enter waiting_human")


def install_runner(pod) -> ScriptRunner:
    scripted = ScriptRunner(pod.turn_manager._runner, pod.store)  # noqa: SLF001
    pod.turn_manager._runner = scripted  # noqa: SLF001
    pod.turn_manager._engine._runner = scripted  # noqa: SLF001
    return scripted


@pytest.mark.asyncio
async def test_decline_rejected_on_declared_wait(podium_config, tmp_path) -> None:
    """Test that decline rejected on declared wait."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, GATE_TEMPLATE)
        install_runner(pod)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "gate-api", "text": "x", "workdir": str(tmp_path)},
        )
        assert status == 202
        turn_id = body["turn_id"]
        await wait_waiting(pod, turn_id)
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"decline": True},
        )
        assert status == 400
        assert "decline" in resp["error"]["message"]

        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"verdict": "approve"},
        )
        assert status == 202
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"


@pytest.mark.asyncio
async def test_human_input_submission_flow(podium_config, tmp_path) -> None:
    """Submission -> materialized message / contract value / transition -> done completes; resubmission 409."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, GATE_TEMPLATE)
        install_runner(pod)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "gate-api", "text": "x", "workdir": str(tmp_path)},
        )
        assert status == 202
        turn_id = body["turn_id"]
        job = await wait_waiting(pod, turn_id)

        collector = FrameCollector()
        pod.bus.subscribe(subscriber=collector, session_id=session_id, sub_id="test_frames")

        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"verdict": "approve"},
        )
        assert status == 202
        assert resp["job_id"] == job["job_id"]

        job_frames = [f for f in collector.frames if f.get("frame") == "job"]
        assert job_frames and job_frames[-1]["job"]["status"] == "completed"
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"
        assert row["response_text"] == "finalize completed"
        jobs = await pod.store.list_jobs_by_turn(turn_id)
        assert [(j["step_id"], j["status"]) for j in jobs] == [
            ("gate", "completed"),
            ("done", "completed"),
        ]
        artifact = await pod.store.get_artifact(turn_id, "verdict")
        assert json.loads(artifact["content"]) == "approve"

        human_msgs = await pod.store.list_job_messages(
            turn_id, job["job_id"], role="user", origin="human"
        )
        assert human_msgs and human_msgs[0]["content_text"] == "approve"
        # Duplicate / late submission -> 409
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"text": "ocean marsh stone elm submit"},
        )
        assert status == 409


@pytest.mark.asyncio
async def test_human_input_reads_a_deep_template_snapshot(podium_config, tmp_path) -> None:
    """A verdict submission reads a 1200-level snapshot without call recursion."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, GATE_TEMPLATE)
        install_runner(pod)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "gate-api", "text": "x", "workdir": str(tmp_path)},
        )
        assert status == 202
        turn_id = body["turn_id"]
        await wait_waiting(pod, turn_id)
        row = await pod.store.get_turn(turn_id)
        snapshot = loads_deep(row["template_json"])
        nested: dict = {"value": "leaf"}
        for _ in range(1200):
            nested = {"next": nested}
        snapshot["deep"] = nested
        await pod.store._conn.execute(  # noqa: SLF001 - prepare a persisted deep snapshot
            "UPDATE turns SET template_json = ? WHERE turn_id = ?",
            (dumps_deep(snapshot), turn_id),
        )
        await pod.store._commit()  # noqa: SLF001 - commit the prepared snapshot

        status, response = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"verdict": "approve"},
        )

        assert status == 202
        assert response["status"] == "completed"


@pytest.mark.asyncio
async def test_namespaced_sub_template_human_step_accepts_verdict(podium_config, tmp_path) -> None:
    """A verdict submitted to a sub-template human step uses its rewritten step and output names."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, SUB_TEMPLATE_GATE)
        await create_template(pod, SUB_TEMPLATE_PARENT)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "sub-template-parent",
                "text": "review this",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        turn_id = body["turn_id"]
        job = await wait_waiting(pod, turn_id)
        assert job["step_id"] == "review#0#gate"

        status, response = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"verdict": "accept"},
        )

        assert status == 202
        assert response["status"] == "completed"
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"
        artifact = await pod.store.get_artifact(turn_id, "review#0#verdict")
        assert artifact is not None
        assert json.loads(artifact["content"]) == "accept"


@pytest.mark.asyncio
async def test_namespaced_sub_template_human_step_accepts_followup_text(
    podium_config, tmp_path
) -> None:
    """A two-phase sub-template human step keeps its rewritten verdict artifact."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, SUB_TEMPLATE_GATE)
        await create_template(pod, SUB_TEMPLATE_PARENT)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "sub-template-parent",
                "text": "review this",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        turn_id = body["turn_id"]
        job = await wait_waiting(pod, turn_id)
        assert job["step_id"] == "review#0#gate"

        status, response = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"verdict": "reject"},
        )
        assert status == 202
        assert response["status"] == "waiting_input"

        status, response = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"text": "the result needs another test"},
        )
        assert status == 202
        assert response["status"] == "completed"
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"
        artifact = await pod.store.get_artifact(turn_id, "review#0#verdict")
        assert artifact is not None
        assert json.loads(artifact["content"]) == "reject"


@pytest.mark.asyncio
async def test_human_input_validation_matrix(podium_config, tmp_path) -> None:
    """Validation matrix: text missing / verdict missing / verdict outside the enum / no-contract templates forbid verdict."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, GATE_TEMPLATE)
        install_runner(pod)
        # No-contract template (submitting verdict -> 400)
        await create_template(pod, FREE_TEMPLATE)
        session_id = await make_session(pod.store, default_provider="fake")
        # free-api goes to its own session (the gate turn occupies the original session, D13)
        session_free = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "gate-api", "text": "x", "workdir": str(tmp_path)},
        )
        turn_id = body["turn_id"]
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input"
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_free}/turns/{turn_id}/human-input",
            data="{",
            headers={"Content-Type": "application/json"},
        )
        assert status == 404
        assert resp["error"]["code"] == "not_found"
        # Another turn without a waiting human confirmation -> 409
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"text": "x"},
        )
        # The gate is waiting at this point — use another nonexistent turn to check 404
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/tn_missing/human-input",
            json={"text": "x"},
        )
        assert status == 404

        for payload in (
            {},
            {"text": "  "},
            {"text": "cloud cloud fern meadow", "verdict": "approve"},
            {"verdict": "moss leaf sage mist"},
        ):
            status, resp = await http_json("POST", url, json=payload)
            assert status == 400, payload
        # Before a valid submission: another turn of the no-contract template (own session) checks "verdict forbidden"
        status, body2 = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_free}/turns",
            json={"conductor_template": "free-api", "text": "x", "workdir": str(tmp_path)},
        )
        assert status == 202
        free_turn = body2["turn_id"]
        free_url = f"{pod.base_url}/api/sessions/{session_free}/turns/{free_turn}/human-input"
        await wait_waiting(pod, free_turn)
        status, resp = await http_json(
            "POST", free_url, json={"text": "feedback", "verdict": "approve"}
        )
        assert status == 400
        # Valid (no contract, plain text)
        status, _ = await http_json("POST", free_url, json={"text": "hill forest shore sky"})
        assert status == 202
        row = await wait_turn(pod, free_turn)
        assert row["status"] == "completed"
        assert row["response_text"] == "hill forest shore sky"
        # The gate turn is still waiting at this point (the two turns do not affect each other); submit the valid value to close it out
        status, _ = await http_json("POST", url, json={"verdict": "approve"})
        assert status == 202
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"


@pytest.mark.asyncio
async def test_recovery_keeps_waiting_human_and_resumes(podium_config, tmp_path) -> None:
    """Startup-recovery exception: waiting_human stays waiting, the turn stays running; submission resumes afterwards."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, GATE_TEMPLATE)
        install_runner(pod)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "gate-api", "text": "x", "workdir": str(tmp_path)},
        )
        turn_id = body["turn_id"]
        await wait_waiting(pod, turn_id)
        # Simulate a process restart: the recovery logic does not touch waiting_human or its turn
        count = await pod.store.mark_nonterminal_incomplete("server_restarted", "t")
        assert count == 0  # turns containing a waiting_human job are not marked incomplete
        job_count = await pod.store.mark_nonterminal_jobs_incomplete("server_restarted", "t")
        assert job_count == 0
        row = await pod.store.get_turn(turn_id)
        assert row["status"] == "running"
        # The engine died with the process (the placeholder handle is stale): submission goes through the resume path
        # —— replace it with a brand-new Engine instance (waiters cleared), simulating the restarted service;
        # the runner keeps the existing ScriptedRunner (already bound to the store)
        fresh_engine = Engine(
            store=pod.store,
            bus=pod.bus,
            runner=pod.turn_manager._runner,  # noqa: SLF001
            manager=pod.turn_manager,  # noqa: SLF001
        )
        pod.turn_manager._engine = fresh_engine  # noqa: SLF001
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"verdict": "approve"},
        )
        assert status == 202
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"
        assert row["response_text"] == "finalize completed"
        jobs = await pod.store.list_jobs_by_turn(turn_id)
        assert [(j["step_id"], j["status"]) for j in jobs] == [
            ("gate", "completed"),
            ("done", "completed"),
        ]


@pytest.mark.asyncio
async def test_cancel_api_during_human_wait(podium_config, tmp_path) -> None:
    """Cancel during the wait (API level, §4.10.3): cancel -> both the job and the turn are cancelled."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, GATE_TEMPLATE)
        install_runner(pod)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "gate-api", "text": "x", "workdir": str(tmp_path)},
        )
        turn_id = body["turn_id"]
        await wait_waiting(pod, turn_id)
        status, _ = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "cancelled"
        jobs = await pod.store.list_jobs_by_turn(turn_id)
        assert jobs[0]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_dual_human_parallel_steps_each_submit_wakes_its_own_waiter(
    podium_config, tmp_path
) -> None:
    """Parallel dual human steps (§8.4 item 12 / T3 multi in-flight): both human branches wait at the
    same time; submitting one by one through the endpoint wakes each own waiter precisely, and the turn
    completes normally (not stuck running forever by "more than one candidate waiter")."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, DUAL_HUMAN_TEMPLATE)
        install_runner(pod)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "dual-human", "text": "x", "workdir": str(tmp_path)},
        )
        assert status == 202
        turn_id = body["turn_id"]
        # Wait until both human jobs are waiting (each parallel wave waits on its own)
        for _ in range(200):
            jobs = await pod.store.list_jobs_by_turn(turn_id)
            waiting = [j for j in jobs if j["status"] == "waiting_human"]
            if len(waiting) == 2:
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("the two human steps did not enter waiting at the same time")
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input"
        # First submission: wakes one of the waiters (the endpoint attributes by job precisely)
        status, _ = await http_json("POST", url, json={"verdict": "approve"})
        assert status == 202

        status, _ = await http_json("POST", url, json={"verdict": "reject"})
        assert status == 202
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"
        jobs = await pod.store.list_jobs_by_turn(turn_id)
        by_step = {j["step_id"]: j["status"] for j in jobs}
        assert by_step["ask1"] == "completed" and by_step["ask2"] == "completed"
        assert by_step["join"] == "completed"
        # Each materialized message is attributed to its own job (no cross-talk)——

        ask_jobs = [j for j in jobs if j["step_id"] in ("ask1", "ask2")]
        texts = {}
        for job in ask_jobs:
            msgs = await pod.store.list_job_messages(
                turn_id, job["job_id"], role="user", origin="human"
            )
            texts[job["step_id"]] = msgs[0]["content_text"] if msgs else None
        assert sorted(texts.values()) == ["approve", "reject"]


@pytest.mark.asyncio
async def test_resume_rejects_duplicate_start(podium_config, tmp_path) -> None:
    """Resume race (P1-3): resuming again while in flight refuses to start a duplicate (no double _drive)."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, GATE_TEMPLATE)
        install_runner(pod)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "gate-api", "text": "x", "workdir": str(tmp_path)},
        )
        turn_id = body["turn_id"]
        await wait_waiting(pod, turn_id)
        # Settle the submission (replicating the submission endpoint's settling actions: job completed + materialized message)
        job = await pod.store.get_waiting_human_job(turn_id)
        from podium.conductor import artifacts as artifacts_mod

        await artifacts_mod.write_artifact(
            pod.store,
            turn_id=turn_id,
            session_id=session_id,
            name="verdict",
            job_id=job["job_id"],
            content=json.dumps("approve", ensure_ascii=False),
            formatted=True,
            format_spec={"type": "enum", "values": ["approve", "reject"]},
            update_mode="overwrite",
            created_at="t",
            chain_turn_ids=[turn_id],
        )
        await pod.store.complete_human_job(job["job_id"], finished_at="t")
        await pod.store.insert_message(
            turn_id=turn_id,
            session_id=session_id,
            message_id=f"hu_{job['job_id']}",
            role="user",
            origin="human",
            content_blocks=[{"type": "text", "text": "restart after spring marsh birch brook"}],
            content_text="restart after spring marsh birch brook",
            started_at="t",
            ended_at="t",
            job_id=job["job_id"],
        )
        # Simulate post-restart submission resume (the first resume: takes over the in-flight registration and starts the task)
        assert await pod.turn_manager.resume_orchestrated_turn(turn_id, job["job_id"]) is True
        task1 = pod.turn_manager._orchestrations[turn_id].task
        # Second resume: in flight -> refuses to start a duplicate (the placeholder task is unchanged)
        assert await pod.turn_manager.resume_orchestrated_turn(turn_id, job["job_id"]) is True
        assert pod.turn_manager._orchestrations[turn_id].task is task1


# ---- the two-phase human form (input_prompts) ----


async def start_two_phase_turn(pod, tmp_path) -> tuple[str, str, dict]:
    """Create a two-phase turn and wait for its choice phase; returns (session_id, turn_id, waiting job row)."""
    await create_template(pod, TWO_PHASE_TEMPLATE)
    install_runner(pod)
    session_id = await make_session(pod.store, default_provider="fake")
    status, body = await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={"conductor_template": "two-phase-api", "text": "x", "workdir": str(tmp_path)},
    )
    assert status == 202
    turn_id = body["turn_id"]
    job = await wait_waiting(pod, turn_id)
    assert job["step_id"] == "confirm"
    return session_id, turn_id, job


@pytest.mark.asyncio
async def test_two_phase_input_pick_switches_wait_then_text_completes(
    podium_config, tmp_path
) -> None:
    """The full two-phase flow: an input pick switches the same job to the follow-up
    text wait (202 waiting_input, payload kind=input / options empty / phase=input),
    then the text submit completes it — step_response takes the text, the verdict
    entry keeps the choice, and the transition follows the verdict."""
    async with running_podium(podium_config) as pod:
        session_id, turn_id, job = await start_two_phase_turn(pod, tmp_path)
        # Phase 1 payload: the verdict form plus the choice phase mark
        payload = json.loads(job["waiting_request_json"])
        assert payload["kind"] == "verdict"
        assert payload["options"] == ["approve", "reject"]
        assert payload["phase"] == "choice"
        # The choice phase takes a verdict only (the single-phase rule unchanged)
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"text": "directly birch spring river mist"},
        )
        assert status == 400
        assert "verdict only" in resp["error"]["message"]
        # The input pick switches the wait instead of completing the job
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"verdict": "reject"},
        )
        assert status == 202
        assert resp["status"] == "waiting_input"
        still = await pod.store.get_waiting_human_job(turn_id)
        assert still is not None and still["job_id"] == job["job_id"]
        followup = json.loads(still["waiting_request_json"])
        assert followup["kind"] == "input"
        assert followup["options"] == []
        assert followup["title"] == "please additional reject feedback"
        assert followup["phase"] == "input"
        assert followup["verdict"] == "reject"
        # The banner context: the choice phase had no snapshot keys, so the picked
        # verdict is the single inputs block
        assert followup["inputs"] == [{"name": "verdict", "content": "reject"}]
        # The follow-up phase takes text only
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"verdict": "approve"},
        )
        assert status == 400
        assert "waiting for the follow-up text" in resp["error"]["message"]
        # The text submit completes the job and the flow follows the verdict (fix step)
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"text": "the login dune thorn rain elm"},
        )
        assert status == 202
        assert resp["status"] == "completed"
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"
        assert row["response_text"] == "finalize completed"
        # Both submitted contents are materialized on the same job; the text is the
        # last one, so step_response takes it (get_job_response_text reads the last)
        human_messages = await pod.store.list_job_messages(
            turn_id, job["job_id"], role="user", origin="human"
        )
        assert [m["content_text"] for m in human_messages] == [
            "reject",
            "the login dune thorn rain elm",
        ]
        response_artifact = await pod.store.get_artifact(turn_id, "confirm.step_response")
        assert response_artifact is not None
        assert response_artifact["content"] == "the login dune thorn rain elm"
        verdict_artifact = await pod.store.get_artifact(turn_id, "verdict")
        assert verdict_artifact is not None
        assert json.loads(verdict_artifact["content"]) == "reject"
        jobs = await pod.store.list_jobs_by_turn(turn_id)
        assert [(j["step_id"], j["status"]) for j in jobs] == [
            ("confirm", "completed"),
            ("fix", "completed"),
        ]


@pytest.mark.asyncio
async def test_mcp_two_phase_human_input_and_duplicate_submission(podium_config, tmp_path) -> None:
    """MCP submits both declared wait phases and keeps the original conflict response."""
    async with running_podium(podium_config) as pod:
        session_id, turn_id, job = await start_two_phase_turn(pod, tmp_path)

        first = await call_mcp_tool(
            pod,
            "submit_human_input",
            {"session_id": session_id, "turn_id": turn_id, "verdict": "reject"},
        )
        assert first["isError"] is False
        assert first["structuredContent"] == {
            "job_id": job["job_id"],
            "status": "waiting_input",
        }

        turn = await call_mcp_tool(
            pod,
            "get_turn",
            {"session_id": session_id, "turn_id": turn_id},
        )
        assert turn["structuredContent"]["waiting_request"]["phase"] == "input"

        second = await call_mcp_tool(
            pod,
            "submit_human_input",
            {
                "session_id": session_id,
                "turn_id": turn_id,
                "text": "add a regression test",
            },
        )
        assert second["isError"] is False
        assert second["structuredContent"] == {
            "job_id": job["job_id"],
            "status": "completed",
        }
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"

        duplicate = await call_mcp_tool(
            pod,
            "submit_human_input",
            {
                "session_id": session_id,
                "turn_id": turn_id,
                "text": "send again",
            },
        )
        assert duplicate["isError"] is True
        assert duplicate["structuredContent"] == {
            "status": 409,
            "error": {
                "code": "not_waiting",
                "message": "this turn has no waiting human confirmation step",
            },
        }


@pytest.mark.asyncio
async def test_two_phase_plain_pick_completes_directly(podium_config, tmp_path) -> None:
    """A pick without an input prompt keeps the single-phase behavior: complete at once,
    step_response takes the verdict, no follow-up wait."""
    async with running_podium(podium_config) as pod:
        session_id, turn_id, job = await start_two_phase_turn(pod, tmp_path)
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"verdict": "approve"},
        )
        assert status == 202
        assert resp["status"] == "completed"
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"
        response_artifact = await pod.store.get_artifact(turn_id, "confirm.step_response")
        assert response_artifact is not None
        assert response_artifact["content"] == "approve"
        assert await pod.store.get_waiting_human_job(turn_id) is None


@pytest.mark.asyncio
async def test_two_phase_recovery_from_input_phase(podium_config, tmp_path) -> None:
    """A restart during the follow-up text phase keeps the wait (the declared-wait
    recovery exception): the phase-2 payload survives, and the text submit after the
    restart resumes the flow to completion."""
    async with running_podium(podium_config) as pod:
        session_id, turn_id, _ = await start_two_phase_turn(pod, tmp_path)
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"verdict": "reject"},
        )
        assert status == 202 and resp["status"] == "waiting_input"
        # Simulate the restart: recovery does not touch the declared wait; a fresh
        # engine replaces the stale one (no in-flight waiter anymore)
        assert await pod.store.mark_nonterminal_jobs_incomplete("server_restarted", "t") == 0
        fresh_engine = Engine(
            store=pod.store,
            bus=pod.bus,
            runner=pod.turn_manager._runner,  # noqa: SLF001
            manager=pod.turn_manager,  # noqa: SLF001
        )
        pod.turn_manager._engine = fresh_engine  # noqa: SLF001
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"text": "restart after forest river moon vale"},
        )
        assert status == 202
        assert resp["status"] == "completed"
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"
        response_artifact = await pod.store.get_artifact(turn_id, "confirm.step_response")
        assert response_artifact is not None
        assert response_artifact["content"] == "restart after forest river moon vale"
