"""Orchestrated publish and external contract tests (WBS C3; the engine's executor is a scripted runner stand-in).

Coverage (§10 C3):
- publish body conductor_template: 202 / template missing 404; the template body
  is not validated on the publish path (write time is the only validation point,
  Issue #201; agent step providers are required at template creation);
- turn detail extensions: mode / provider=null / response / jobs;
- ?provider= matches single turns only, ?mode= filters orchestrated turns,
  invalid mode 400;
- jobs / artifacts query endpoints (including 404 and ownership checks);
- WS job frames (the pending -> running -> terminal lifecycle of a step job)
  and the terminal turn frame carrying the response;
- cancel propagation: the cancel API sets the user-cancel flag -> the current
  job wraps up -> the turn is cancelled.
"""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock

import aiohttp
import pytest

from conftest import create_template_for_test, make_session, running_podium, wait_turn_terminal
from podium.conductor.input_protocol import ORIGINAL_REQUIREMENT_ARTIFACT
from podium.conductor.jobs import JobOutcome
from podium.deep_json import dumps_deep, loads_deep
from podium.ids import now_ts


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        body = await resp.json()
        return resp.status, body


TEMPLATE = {
    "name": "demo-pipeline",
    "entry": "a",
    "steps": {
        "a": {
            "provider": "fake",
            "config": "做 A",
            "routing": [{"when": True, "to": "b"}],
        },
        "b": {"provider": "fake", "config": "做 B"},
    },
}


class ScriptedRunner:
    """Scripted runner: every step outputs a fixed text, and the reply becomes the turn content.

    It replicates JobRunner's job-row state persistence (running -> terminal)
    and the job frames (via _publish_job_frame), so the WS job frame
    assertions exercise the real publish path.
    """

    def __init__(self, real_runner, outputs: dict[str, str], status: str = "completed"):
        self.real = real_runner
        self.outputs = outputs
        self.status = status
        self.server_base_url = real_runner.server_base_url
        # 输出提交模拟：formatter job 用 aiohttp 按提示词里的令牌 POST auto 值
        self._submit_tokens: dict[str, str] = {}

    async def _maybe_submit(self, ctx) -> None:
        prompt_text = ctx.prompt_blocks[0]["text"] if ctx.prompt_blocks else ""
        if "output-submit" not in prompt_text or ctx.orchestration is None:
            return
        import re as _re

        scripted = self.outputs.get(ctx.conversation or "_main")
        explicit = scripted.get("submit") if isinstance(scripted, dict) else None
        if explicit is not None:
            value = explicit
        else:
            from test_engine import auto_submit_value

            value = auto_submit_value(prompt_text)
        if value is None:
            return
        token = self._submit_tokens.get(ctx.job_id)
        if token is None:
            token_match = _re.search(r"Authorization: Bearer (\S+)", prompt_text)
            token = token_match.group(1) if token_match is not None else None
            if token is None:
                return
            self._submit_tokens[ctx.job_id] = token
        import aiohttp

        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{self.server_base_url}/api/internal/output-submit",
                json={"token": token, "value": value},
            ) as resp,
        ):
            await resp.read()

    async def run_job(self, ctx, *, retry_decider=None):
        store = self.real._store  # noqa: SLF001 - test wiring
        if ctx.job_id is not None:
            await store.update_job(ctx.job_id, status="running", started_at=ctx.created_at)
            await self.real._publish_job_frame(ctx)  # noqa: SLF001
        scripted_text = self.outputs.get(ctx.conversation or "_main", "默认输出")
        # dict 形态 = {"text": 消息文本, "submit": 该槽 formatter 的提交值}
        text = scripted_text.get("text", "") if isinstance(scripted_text, dict) else scripted_text
        # The user-cancel flag (set by the cancel API) -> the current job wraps up as cancelled
        status = self.status
        if ctx.orchestration is not None and ctx.orchestration.user_cancel_requested:
            status = "cancelled"
            text = ""
        if ctx.job_id is not None:
            await store.insert_message(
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
            await store.update_job(
                ctx.job_id,
                status=status,
                exit_code=0 if status == "completed" else None,
                finished_at=ctx.created_at,
            )
            await self.real._publish_job_frame(ctx)  # noqa: SLF001
        await self._maybe_submit(ctx)
        return JobOutcome(status=status)


async def create_template(pod, body: dict) -> None:
    status, _ = await create_template_for_test(pod, body)
    assert status == 201


def deeply_embedded_template(depth: int) -> dict:
    """Build a saved execution snapshot with nested embedded sub-templates."""
    body = {
        "name": "leaf",
        "entry": "run",
        "steps": {"run": {"provider": "fake", "config": "run"}},
    }
    for index in range(depth):
        body = {
            "name": f"level_{index}",
            "entry": "child",
            "steps": {
                "child": {
                    "type": "sub_template",
                    "template_ref": body["name"],
                    "template": body,
                }
            },
        }
    return body


async def wait_turn(store, turn_id: str) -> dict:
    for _ in range(200):
        row = await store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.05)
    raise AssertionError("the turn did not reach a terminal state in time")


def install_runner(pod, outputs: dict[str, str], status: str = "completed") -> ScriptedRunner:
    scripted = ScriptedRunner(pod.turn_manager._runner, outputs, status)  # noqa: SLF001
    pod.turn_manager._runner = scripted  # noqa: SLF001
    pod.turn_manager._engine._runner = scripted  # noqa: SLF001
    return scripted


# ---- Publish body conductor_template ----


@pytest.mark.asyncio
async def test_orchestrated_publish_persists_input_sources_and_restart_origin(
    podium_config, tmp_path
) -> None:
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        template = {
            "name": "input-origin",
            "entry": "begin",
            "steps": {"begin": {"provider": "fake", "config": "Start"}},
        }
        pod.turn_manager._engine.run_turn = AsyncMock()  # noqa: SLF001 - isolate storage

        first = await pod.turn_manager.publish_orchestrated_turn(
            session_id=session_id,
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "Build the page."}],
            template_row={"name": template["name"], "body_json": dumps_deep(template)},
        )
        await first.task
        first_row = await pod.store.get_turn(first.turn_id)
        assert first_row is not None
        assert first_row["input_source"] == "user"
        assert first_row["original_requirement_turn_id"] == first.turn_id
        artifact = await pod.store.get_artifact(first.turn_id, ORIGINAL_REQUIREMENT_ARTIFACT)
        assert artifact is not None
        assert artifact["content"] == "Build the page."
        paths = await pod.store.list_turn_startup_paths(first.turn_id)
        assert [json.loads(item["path_json"]) for item in paths] == [["begin"]]

        await pod.store.update_turn(
            first.turn_id,
            status="incomplete",
            error_code="server_restarted",
            finished_at=now_ts(),
        )
        pod.turn_manager.release_orchestration(first.turn_id)

        restarted = await pod.turn_manager.publish_orchestrated_turn(
            session_id=session_id,
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "continue"}],
            template_row={"name": template["name"], "body_json": dumps_deep(template)},
            input_source="system",
        )
        await restarted.task
        restarted_row = await pod.store.get_turn(restarted.turn_id)
        assert restarted_row is not None
        assert restarted_row["input_source"] == "system"
        assert restarted_row["original_requirement_turn_id"] == first.turn_id
        restarted_artifact = await pod.store.get_artifact(
            restarted.turn_id, ORIGINAL_REQUIREMENT_ARTIFACT
        )
        assert restarted_artifact is not None
        assert restarted_artifact["content"] == "Build the page."
        assert restarted_artifact["source_turn_id"] == first.turn_id
        pod.turn_manager.release_orchestration(restarted.turn_id)


@pytest.mark.asyncio
async def test_legacy_restart_does_not_infer_original_requirement(podium_config, tmp_path) -> None:
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        template = {
            "name": "legacy-restart",
            "entry": "begin",
            "steps": {"begin": {"provider": "fake", "config": "Start"}},
        }
        await pod.store.insert_turn(
            turn_id="tn_legacy_previous",
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "continue"}],
            status="incomplete",
            created_at="t0",
            mode="orchestrated",
            template_name=template["name"],
            template_json=dumps_deep(template),
            input_source="legacy_unknown",
        )
        pod.turn_manager._engine.run_turn = AsyncMock()  # noqa: SLF001

        restarted = await pod.turn_manager.publish_orchestrated_turn(
            session_id=session_id,
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "again"}],
            template_row={"name": template["name"], "body_json": dumps_deep(template)},
            input_source="system",
        )
        await restarted.task
        row = await pod.store.get_turn(restarted.turn_id)
        assert row is not None
        assert row["original_requirement_turn_id"] is None
        assert (
            await pod.store.get_artifact(restarted.turn_id, ORIGINAL_REQUIREMENT_ARTIFACT) is None
        )
        pod.turn_manager.release_orchestration(restarted.turn_id)


@pytest.mark.asyncio
async def test_legacy_template_artifact_keeps_original_requirement_name(
    podium_config, tmp_path
) -> None:
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        template = {
            "name": "legacy-artifact-name",
            "entry": "begin",
            "steps": {
                "begin": {
                    "provider": "fake",
                    "config": "Start",
                    "outputs": [
                        {
                            "name": ORIGINAL_REQUIREMENT_ARTIFACT,
                            "format": {"type": "string"},
                        }
                    ],
                }
            },
        }
        pod.turn_manager._engine.run_turn = AsyncMock()  # noqa: SLF001

        active = await pod.turn_manager.publish_orchestrated_turn(
            session_id=session_id,
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "Build the page."}],
            template_row={"name": template["name"], "body_json": dumps_deep(template)},
        )
        await active.task
        row = await pod.store.get_turn(active.turn_id)
        assert row is not None
        assert row["original_requirement_turn_id"] == active.turn_id
        assert await pod.store.get_artifact(active.turn_id, ORIGINAL_REQUIREMENT_ARTIFACT) is None
        await pod.store.upsert_artifact(
            turn_id=active.turn_id,
            session_id=session_id,
            name=ORIGINAL_REQUIREMENT_ARTIFACT,
            job_id="jb_legacy_output",
            formatted=True,
            format_json=json.dumps({"type": "string"}),
            update_mode="overwrite",
            content=json.dumps("Template value"),
            created_at="t1",
        )
        artifact = await pod.store.get_artifact(active.turn_id, ORIGINAL_REQUIREMENT_ARTIFACT)
        assert artifact is not None
        assert artifact["job_id"] == "jb_legacy_output"
        pod.turn_manager.release_orchestration(active.turn_id)


@pytest.mark.asyncio
async def test_deep_template_snapshot_publishes_and_resumes(podium_config, tmp_path) -> None:
    """Publish and restart recovery both accept a 1200-level execution snapshot."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        template = deeply_embedded_template(1200)
        pod.turn_manager._engine.run_turn = AsyncMock()  # noqa: SLF001 - isolate persistence
        pod.turn_manager._engine.resume_turn = AsyncMock()  # noqa: SLF001 - inspect recovery

        active = await pod.turn_manager.publish_orchestrated_turn(
            session_id=session_id,
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "run"}],
            template_row={"name": template["name"], "body_json": dumps_deep(template)},
        )
        await active.task
        row = await pod.store.get_turn(active.turn_id)
        restored = loads_deep(row["template_json"])
        for _ in range(1200):
            restored = restored["steps"]["child"]["template"]
        assert restored["name"] == "leaf"
        status, detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{active.turn_id}"
        )
        assert status == 200
        assert detail["steps_total"] == 1

        await pod.store.update_turn(active.turn_id, status="running")
        assert await pod.turn_manager.resume_orchestrated_turn(active.turn_id, "job_resume")
        resumed = pod.turn_manager._orchestrations[active.turn_id]  # noqa: SLF001
        await resumed.task
        recovered = pod.turn_manager._engine.resume_turn.await_args.kwargs["template"]  # noqa: SLF001
        for _ in range(1200):
            recovered = recovered["steps"]["child"]["template"]
        assert recovered["name"] == "leaf"


@pytest.mark.asyncio
async def test_step_model_flows_to_job_and_spawn_context(podium_config, tmp_path) -> None:
    """步骤级 model（musical Issue #79）：agent 步骤声明的 model 落到 jobs.model 并
    传入 spawn 上下文（JobCtx.model 非空时 spawn argv 带 --model=<value>，与单一
    turn 共用同一段 argv 组装）；未声明 model 的步骤保持 None（provider 缺省行为）。"""
    async with running_podium(podium_config) as pod:
        template = {
            **TEMPLATE,
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "做 A",
                    "model": "acme/step-model",
                    "routing": [{"when": True, "to": "b"}],
                },
                "b": {"provider": "fake", "config": "做 B"},
            },
        }
        await create_template(pod, template)
        install_runner(pod, {"a": "方案正文 OUT", "b": "完成"})
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={
                "conductor_template": "demo-pipeline",
                "workdir": str(tmp_path),
                "text": "用户输入",
            },
        )
        assert status == 202
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        # 步骤 a 带 model、步骤 b 不带
        status, jobs = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{body['session_id']}/turns/{turn_id}/jobs"
        )
        assert status == 200 and jobs["total"] == 2
        models_by_step = {item["step_id"]: item.get("model") for item in jobs["items"]}
        assert models_by_step["a"] == "acme/step-model"
        assert models_by_step["b"] is None


@pytest.mark.asyncio
async def test_step_model_human_rejected(podium_config, tmp_path) -> None:
    """human 步骤声明 model → 400 template_invalid（与 provider / agent / thought_level 同口径）。"""
    async with running_podium(podium_config) as pod:
        template = {
            **TEMPLATE,
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "做 A",
                    "routing": [{"when": True, "to": "h"}],
                },
                "h": {"type": "human", "config": "等人工", "model": "acme/x"},
            },
        }
        status, body = await create_template_for_test(pod, template)
        assert status == 400
        assert "a human step must not declare model" in body["error"]["message"]


@pytest.mark.asyncio
async def test_publish_orchestrated_turn_ignores_model(podium_config, tmp_path) -> None:
    """model (Issue #21): an orchestrated publish ignores the publish `model` — the turn row stores NULL
    (the step configuration carries the model choice); the session default still records it like
    provider / workdir, and a later single turn falls back to it."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "方案正文 OUT", "b": "完成"})
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={
                "conductor_template": "demo-pipeline",
                "workdir": str(tmp_path),
                "text": "用户输入",
                "model": "acme/big-one",
                "auto_choose_enabled": True,
            },
        )
        assert status == 202
        session_id, turn_id = body["session_id"], body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        assert row["auto_choose_enabled"] == 1
        # The orchestration turn does not consume the publish model
        assert row["model"] is None
        # The session default still records it (same reading as provider / workdir)
        session_row = await pod.store.get_session(session_id)
        assert session_row["default_model"] == "acme/big-one"
        # A later single turn falls back to the session default
        status, single = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"text": "后续单步"},
        )
        assert status == 202
        single_row = await wait_turn(pod.store, single["turn_id"])
        assert single_row["model"] == "acme/big-one"


@pytest.mark.asyncio
async def test_publish_orchestrated_turn_end_to_end(podium_config, tmp_path) -> None:
    """Orchestrated publish -> engine execution -> turn completed + artifact + jobs / deliverables / endpoints."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "方案正文 OUT", "b": "完成"})
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={
                "conductor_template": "demo-pipeline",
                "workdir": str(tmp_path),
                "text": "用户输入",
            },
        )
        assert status == 202
        session_id, turn_id = body["session_id"], body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        assert row["mode"] == "orchestrated"
        assert (
            row["provider"] == "fake"
        )  # C6 convergence: recorded uniformly as the entry step provider
        assert row["template_name"] == "demo-pipeline"
        assert row["response_text"] == "完成"  # default reply = the last executed step's output
        # turn detail: jobs / response (deliverables is gone in v4 — the artifacts pool is directly consumable)
        status, detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"
        )
        assert status == 200
        assert detail["mode"] == "orchestrated"
        assert detail["response"] == "完成"
        assert [j["step_id"] for j in detail["jobs"]] == ["a", "b"]
        # jobs endpoint and single lookup
        status, jobs = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs"
        )
        assert status == 200 and jobs["total"] == 2
        assert all(item["execution_data_ready"] is True for item in jobs["items"])
        job_id = jobs["items"][0]["job_id"]
        status, job = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}"
        )
        assert status == 200 and job["step_id"] == "a"
        status, _ = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs/jb_missing"
        )
        assert status == 404
        # artifacts endpoint
        status, arts = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts"
        )
        # The original requirement plus the two step response entries.
        assert status == 200 and arts["total"] == 3
        by_name = {item["name"]: item["content"] for item in arts["items"]}
        assert by_name[ORIGINAL_REQUIREMENT_ARTIFACT] == "用户输入"
        assert by_name["a.step_response"] == "方案正文 OUT"
        status, art = await http_json(
            "GET",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts/a.step_response",
        )
        assert status == 200 and art["name"] == "a.step_response"
        status, _ = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts/ghost"
        )
        assert status == 404


@pytest.mark.asyncio
async def test_publish_orchestrated_broadcasts_user_message_frame(podium_config, tmp_path) -> None:
    """An orchestrated publish also pushes the user input as a message frame right after the
    pending turn frame (the simple path has the same guarantee; see test_turn_manager)."""
    from podium.bus import Subscriber

    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "方案正文 OUT", "b": "完成"})
        session_id = await make_session(pod.store)
        sub: Subscriber = Subscriber(maxsize=500, on_overflow=lambda: None)
        pod.bus.subscribe(subscriber=sub, session_id=session_id, sub_id=f"test-{session_id}")

        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "demo-pipeline",
                "workdir": str(tmp_path),
                "text": "用户输入",
            },
        )
        assert status == 202
        await wait_turn(pod.store, body["turn_id"])

        frames = []
        while not sub.queue.empty():
            frames.append(sub.queue.get_nowait())
        assert frames[0]["frame"] == "turn"
        assert frames[0]["turn"]["status"] == "pending"
        # The user_input first-class event frame sits between the turn frame and the message frame
        # (the 2026-11-03 event model finalization; simple path with the same guarantee)
        assert frames[1]["frame"] == "event"
        assert frames[1]["event"]["event"] == "user_input"
        assert frames[2]["frame"] == "message"
        message = frames[2]["message"]
        assert message["turn_id"] == body["turn_id"]
        assert message["role"] == "user"
        assert message["origin"] == "podium"
        assert message["text"] == "用户输入"


@pytest.mark.asyncio
async def test_publish_template_not_found(podium_config, tmp_path) -> None:
    """conductor_template missing -> 404."""
    async with running_podium(podium_config) as pod:
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={
                "conductor_template": "ghost",
                "workdir": str(tmp_path),
                "text": "x",
            },
        )
        assert status == 404
        assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_write_time_provider_validation_and_no_publish_check(podium_config, tmp_path) -> None:
    """Write time is the only validation point (Issue #201):

    - write time: a template whose agent steps lack providers is rejected (400 template_invalid),
      nothing is written;
    - publish: a template containing a built-in step (loop_count_detector declares no provider)
      publishes fine on a session without a default provider — the removed publish-time check
      used to falsely reject exactly this (the FeatureDevelop regression).
    """
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "A", "b": "B"})
        # 1) Write time: agent steps without a provider are rejected and nothing is written
        no_provider_template = {
            **TEMPLATE,
            "name": "no-provider",
            "steps": {
                "a": {"config": "做 A"},
                "b": {"config": "做 B"},
            },
        }
        status, body = await create_template_for_test(pod, no_provider_template)
        assert status == 400
        assert body["error"]["code"] == "template_invalid"
        assert "provider" in body["error"]["message"]
        assert await pod.store.get_template("no-provider") is None
        # 2) Publish does not validate templates: template-mode session creation (no provider,
        #    no session default) with a built-in detector step succeeds end to end
        detector_template = {
            **TEMPLATE,
            "name": "with-detector",
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "做 A",
                    "routing": [{"when": True, "to": "watch"}],
                },
                "watch": {
                    "type": "loop_count_detector",
                    "watch": "a",
                    "limit": 2,
                    "routing": [
                        {
                            "when": [{"output": "loop", "op": "match", "value": False}],
                            "to": "end",
                        },
                        {
                            "when": [{"output": "loop", "op": "match", "value": True}],
                            "to": "end",
                        },
                    ],
                },
            },
        }
        await create_template(pod, detector_template)
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={"conductor_template": "with-detector", "workdir": str(tmp_path), "text": "x"},
        )
        assert status == 202
        row = await wait_turn(pod.store, body["turn_id"])
        assert row["status"] == "completed"
        jobs = await pod.store.list_jobs_by_turn(body["turn_id"])
        detector_jobs = [j for j in jobs if j["step_id"] == "watch"]
        assert detector_jobs and all(j["provider"] == "loop_count_detector" for j in detector_jobs)
        # 3) Append to an existing session without a default provider publishes the same way
        session_id = await make_session(pod.store, default_provider=None)
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "with-detector",
                "text": "x",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        await wait_turn(pod.store, body["turn_id"])


# ---- Filter semantics ----


@pytest.mark.asyncio
async def test_turn_list_filters_provider_and_mode(podium_config, tmp_path) -> None:
    """?provider= matches single turns only; ?mode= filters; invalid mode 400."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "A", "b": "B"})
        session_id = await make_session(pod.store, default_provider="fake")
        # One single turn (workdir given explicitly, avoiding the 400 for a missing session default directory)
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"text": "单一", "workdir": str(tmp_path)},
        )
        assert status == 202
        await wait_turn_terminal(pod.store, body["turn_id"])
        # One orchestrated turn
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
        await wait_turn(pod.store, body["turn_id"])
        base = f"{pod.base_url}/api/sessions/{session_id}/turns"
        status, listing = await http_json("GET", f"{base}?provider=fake")
        assert status == 200
        # C6 convergence: an orchestrated turn's provider = the entry step's provider, so ?provider=
        # works across all turns (one single + one orchestrated)
        assert listing["total"] == 2
        assert {i["mode"] for i in listing["items"]} == {"single", "orchestrated"}
        status, listing = await http_json("GET", f"{base}?provider=ghost")
        assert listing["total"] == 0
        status, listing = await http_json("GET", f"{base}?mode=orchestrated")
        assert listing["total"] == 1
        assert listing["items"][0]["mode"] == "orchestrated"
        status, listing = await http_json("GET", f"{base}?mode=single")
        assert listing["total"] == 1
        status, body = await http_json("GET", f"{base}?mode=bogus")
        assert status == 400


# ---- WS job frames ----


@pytest.mark.asyncio
async def test_ws_job_frames_and_terminal_response(podium_config, tmp_path) -> None:
    """Subscribing to an orchestrated turn: job frames arrive (pending / running / terminal); the terminal turn frame carries the response."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "A 输出", "b": "B 输出"})
        session_id = await make_session(pod.store, default_provider="fake")
        session = aiohttp.ClientSession()
        ws = await session.ws_connect(f"ws://127.0.0.1:{pod.port}/ws/client")
        await ws.receive(timeout=5)  # hello
        await ws.send_str(json.dumps({"frame": "subscribe", "session_id": session_id}))
        ack_msg = await asyncio.wait_for(ws.receive(), timeout=5)
        ack = json.loads(ack_msg.data)
        assert ack["frame"] == "sub_ack"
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
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        # Collect frames (for a limited time)
        job_frames: list[dict] = []
        turn_terminal = None
        try:
            while True:
                frame = await asyncio.wait_for(ws.receive(), timeout=1.0)
                if frame.type != aiohttp.WSMsgType.TEXT:
                    break
                data = json.loads(frame.data)
                if data.get("frame") == "job":
                    job_frames.append(data["job"])
                if data.get("frame") == "turn" and data["turn"]["status"] == "completed":
                    turn_terminal = data["turn"]
        except TimeoutError:
            pass
        # Job frames: the full pending / running / completed lifecycle of a is visible
        statuses = [(f["step_id"], f["status"]) for f in job_frames]
        assert ("a", "pending") in statuses
        assert ("a", "running") in statuses
        assert ("a", "completed") in statuses
        assert ("b", "completed") in statuses
        ready_steps = {
            frame["step_id"] for frame in job_frames if frame.get("execution_data_ready") is True
        }
        assert ready_steps == {"a", "b"}
        # The terminal turn frame carries the response
        assert turn_terminal is not None and turn_terminal["response"] == "B 输出"
        await ws.close()
        await session.close()


# ---- Cancel propagation ----


@pytest.mark.asyncio
async def test_cancel_orchestrated_turn_propagates(podium_config, tmp_path) -> None:
    """cancel API: sets the user-cancel flag -> the current job wraps up -> the turn is cancelled with an empty reply."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)

        class HangingRunner(ScriptedRunner):
            async def run_job(self, ctx, *, retry_decider=None):
                store = self.real._store  # noqa: SLF001
                if ctx.job_id is not None:
                    await store.update_job(ctx.job_id, status="running", started_at=ctx.created_at)
                for _ in range(200):
                    if ctx.orchestration is not None and ctx.orchestration.user_cancel_requested:
                        break
                    await asyncio.sleep(0.05)
                if ctx.job_id is not None:
                    await store.update_job(
                        ctx.job_id, status="cancelled", finished_at=ctx.created_at
                    )
                return JobOutcome(status="cancelled")

        scripted = HangingRunner(pod.turn_manager._runner, {})
        pod.turn_manager._runner = scripted  # noqa: SLF001
        pod.turn_manager._engine._runner = scripted  # noqa: SLF001
        session_id = await make_session(pod.store, default_provider="fake")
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
        status, body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "cancelled"
        assert row["response_text"] is None


@pytest.mark.asyncio
async def test_cancel_publish_window_via_placeholder_handle(podium_config, tmp_path) -> None:
    """Cancel in the publish window (P2): the placeholder context carries a handle; after the cancel API
    sets the flag the engine checks before advancing — the current job wraps up as cancelled and the
    turn ends cancelled."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)

        class FlagAwareRunner(ScriptedRunner):
            async def run_job(self, ctx, *, retry_decider=None):
                store = self.real._store  # noqa: SLF001
                if ctx.job_id is not None:
                    await store.update_job(ctx.job_id, status="running", started_at=ctx.created_at)
                status = self.status
                if ctx.orchestration is not None and ctx.orchestration.user_cancel_requested:
                    status = "cancelled"
                text = self.outputs.get(ctx.conversation or "_main", "默认输出")
                if status != "completed":
                    text = ""
                if ctx.job_id is not None:
                    await store.insert_message(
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
                    await store.update_job(ctx.job_id, status=status, finished_at=ctx.created_at)
                return JobOutcome(status=status)

        scripted = FlagAwareRunner(pod.turn_manager._runner, {"a": "A", "b": "B"})
        pod.turn_manager._runner = scripted  # noqa: SLF001
        pod.turn_manager._engine._runner = scripted  # noqa: SLF001
        session_id = await make_session(pod.store, default_provider="fake")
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
        # Cancel immediately: whether it lands in the publish window (placeholder context) or the first
        # job is in flight, the engine wraps up as cancelled before advancing / after the job ends
        status, _ = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "cancelled"
        assert row["response_text"] is None
        # Cancelling in the publish window: the placeholder context's handle flag was set (cancel API propagation)
        placeholder = pod.turn_manager._orchestrations.get(turn_id)
        if (
            placeholder is not None
        ):  # None after the engine releases the terminal state — a normal path
            assert placeholder.orchestration.user_cancel_requested is True


# ---- agent 步骤多 provider 候选：入口身份取第一候选（C6）----


PROVIDERS_TEMPLATE = {
    "name": "demo-providers",
    "entry": "a",
    "steps": {
        "a": {
            "providers": [{"provider": "fake"}, {"provider": "kimi"}],
            "config": "做 A",
            "routing": [{"when": True, "to": "end"}],
        },
    },
}


class FirstAttemptFailsRunner(ScriptedRunner):
    """第一家（fake）的第一次尝试按额度不足失败，后续尝试走正常成功路径。"""

    def __init__(self, real_runner, outputs: dict[str, str]) -> None:
        super().__init__(real_runner, outputs)
        self._switched = False

    async def run_job(self, ctx, *, retry_decider=None):
        if (
            ctx.conversation == "a"
            and ctx.provider == "fake"
            and ctx.job_id is not None
            and not self._switched
        ):
            self._switched = True
            store = self.real._store  # noqa: SLF001 - test wiring
            await store.update_job(
                ctx.job_id,
                status="error",
                error_code="quota_exceeded",
                error_message="insufficient quota",
                finished_at=ctx.created_at,
            )
            await self.real._publish_job_frame(ctx)  # noqa: SLF001
            return JobOutcome(status="error")
        return await super().run_job(ctx, retry_decider=retry_decider)


@pytest.mark.asyncio
async def test_providers_entry_identity_stays_first_candidate(podium_config, tmp_path) -> None:
    """发布身份取入口步骤的第一候选；中途切换不改写 turn provider，
    job 行带 attempt_no / previous_job_id 供 API 展示。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, PROVIDERS_TEMPLATE)
        switching = FirstAttemptFailsRunner(pod.turn_manager._runner, {"a": "第二家完成"})  # noqa: SLF001
        pod.turn_manager._runner = switching  # noqa: SLF001
        pod.turn_manager._engine._runner = switching  # noqa: SLF001
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={
                "conductor_template": "demo-providers",
                "workdir": str(tmp_path),
                "text": "用户输入",
            },
        )
        assert status == 202
        session_id, turn_id = body["session_id"], body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        # 入口身份 = 第一候选（fake），中途切到 kimi 不改写
        assert row["provider"] == "fake"
        assert pod.turn_manager.turn_identity(row) == "demo-providers:fake"  # noqa: SLF001
        # job 行：同一 step 两次尝试，attempt 链完整
        status, jobs = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs"
        )
        assert status == 200 and jobs["total"] == 2
        first, second = jobs["items"]
        assert first["provider"] == "fake" and first["status"] == "error"
        assert first["attempt_no"] == 1 and first["previous_job_id"] is None
        assert second["provider"] == "kimi" and second["status"] == "completed"
        assert second["attempt_no"] == 2 and second["previous_job_id"] == first["job_id"]
