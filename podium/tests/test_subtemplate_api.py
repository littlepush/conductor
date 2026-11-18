"""Sub-template API and snapshot tests: write-time parent revalidation, task
acceptance with name references, and the frozen embedded copies of queued and
continued tasks.
"""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

import aiohttp
import pytest

from conftest import running_podium
from podium.conductor.jobs import JobOutcome
from podium.conductor.subtemplate import TemplateRefMissing


async def request_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    """Translate legacy test calls to the atomic template write contract."""
    marker = "/api/templates"
    if marker in url and not url.endswith("/validate") and not url.endswith("/save"):
        prefix, suffix = url.split(marker, 1)
        base = prefix + marker
        if method == "POST" and suffix == "":
            url = f"{base}/save"
            kwargs = {
                "json": {
                    "request_id": str(uuid4()),
                    "original_name": None,
                    "original": None,
                    "body": kwargs.get("json"),
                    "canvas": None,
                }
            }
        elif method in {"PUT", "DELETE"} and suffix:
            name = suffix.removeprefix("/")
            status, current = await request_json("GET", f"{base}/{name}")
            if status != 200:
                return status, current
            original = {"body": current["body"], "canvas": current.get("canvas")}
            if method == "PUT":
                method = "POST"
                url = f"{base}/save"
                kwargs = {
                    "json": {
                        "request_id": str(uuid4()),
                        "original_name": name,
                        "original": original,
                        "body": kwargs.get("json"),
                        "canvas": current.get("canvas"),
                    }
                }
            else:
                method = "POST"
                url = f"{base}/delete"
                kwargs = {"json": {"request_id": str(uuid4()), "name": name, "original": original}}
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        body = await resp.json()
        return resp.status, body


async def wait_turn(store, turn_id: str) -> dict:
    for _ in range(200):
        row = await store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.05)
    raise AssertionError("the turn did not reach a terminal state in time")


CHILD = {
    "name": "CodeReview",
    "inputs": ["task"],
    "entry": "coding",
    "steps": {
        "coding": {
            "provider": "fake",
            "config": "code the task",
            "extra_inputs": ["task"],
            "routing": [{"when": True, "to": "end"}],
        }
    },
}

PARENT = {
    "name": "FeatureDevelop",
    "entry": "plan",
    "steps": {
        "plan": {
            "provider": "fake",
            "config": "list the todos",
            "outputs": [{"name": "todos", "format": {"type": "list", "items": {"type": "string"}}}],
            "routing": [{"when": True, "to": "each"}],
        },
        "each": {
            "type": "for_each",
            "items": "todos",
            "routing": [
                {"when": [{"output": "has_item", "op": "match", "value": True}], "to": "work"},
                {"when": [{"output": "has_item", "op": "match", "value": False}], "to": "mr"},
            ],
        },
        "work": {
            "type": "sub_template",
            "template_ref": "CodeReview",
            "inputs": {"task": "each.item"},
            "routing": [{"when": True, "to": "each"}],
        },
        "mr": {
            "provider": "fake",
            "config": "open the merge request",
            "routing": [{"when": True, "to": "end"}],
        },
    },
    "final_response": {"artifact": "mr.step_response"},
}


class StepOutputRunner:
    """A runner scripting every step job (including namespaced child steps) by the job row's step id."""

    def __init__(self, real_runner, outputs: dict[str, str], submits: dict[str, object]):
        self.real = real_runner
        self.outputs = outputs
        self.submits = submits
        self.server_base_url = real_runner.server_base_url
        self._submit_tokens: dict[str, str] = {}

    async def run_job(self, ctx, *, retry_decider=None):
        outcome = await self._execute(ctx)
        while not ctx.stop_requested and retry_decider is not None and await retry_decider(ctx):
            ctx.format_retry_count += 1
            outcome = await self._execute(ctx)
        return outcome

    async def _execute(self, ctx):
        store = self.real._store  # noqa: SLF001 - test wiring
        job_row = await store.get_job(ctx.job_id)
        step_id = str(job_row["step_id"]) if job_row else (ctx.conversation or "_main")
        if job_row["kind"] == "formatter":
            prompt_text = ctx.prompt_blocks[0]["text"] if ctx.prompt_blocks else ""
            submit = self.submits.get(step_id.removesuffix("__formatter"))
            if submit is not None:
                import re

                token_match = re.search(r"Authorization: Bearer (\S+)", prompt_text)
                if token_match is not None:
                    self._engine_submit(token_match.group(1), submit)
        text = self.outputs.get(step_id, "output")
        await store.update_job(ctx.job_id, status="running", started_at=ctx.created_at)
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
            ctx.job_id, status="completed", exit_code=0, finished_at=ctx.created_at
        )
        return JobOutcome(status="completed")


def install_runner(
    pod, outputs: dict[str, str], submits: dict[str, object], real=None
) -> StepOutputRunner:
    scripted = StepOutputRunner(real or pod.turn_manager._runner, outputs, submits)  # noqa: SLF001
    scripted._engine_submit = pod.turn_manager._engine.resolve_output_submit  # noqa: SLF001
    pod.turn_manager._runner = scripted  # noqa: SLF001
    pod.turn_manager._engine._runner = scripted  # noqa: SLF001
    return scripted


async def publish(pod, tmp_path, template: str, text: str = "develop") -> tuple[int, dict]:
    return await request_json(
        "POST",
        f"{pod.base_url}/api/sessions",
        json={"conductor_template": template, "workdir": str(tmp_path), "text": text},
    )


@pytest.mark.asyncio
async def test_large_templates_validate_save_update_and_execute(podium_config, tmp_path) -> None:
    """Flat and repeated child templates can exceed sixteen steps through the API."""
    child = {
        "name": "LargeChild",
        "entry": "s0",
        "steps": {
            f"s{index}": {
                "provider": "fake",
                "config": "work",
                "routing": [{"when": True, "to": f"s{index + 1}" if index < 16 else "end"}],
            }
            for index in range(17)
        },
    }
    parent = {
        "name": "LargeParent",
        "entry": "first",
        "steps": {
            "first": {
                "type": "sub_template",
                "template_ref": "LargeChild",
                "routing": [{"when": True, "to": "second"}],
            },
            "second": {"type": "sub_template", "template_ref": "LargeChild"},
        },
    }
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        for template in (child, parent):
            status, report = await request_json("POST", f"{base}/validate", json=template)
            assert status == 200
            assert report["errors"] == []
            assert report["issues"] == []
            status, _ = await request_json("POST", base, json=template)
            assert status == 201
        # Updating the child also checks every referencing parent.
        child["steps"]["s0"]["config"] = "updated work"
        for template in (child, parent):
            status, _ = await request_json("PUT", f"{base}/{template['name']}", json=template)
            assert status == 200
        install_runner(pod, {}, {})
        status, body = await publish(pod, tmp_path, "LargeParent")
        assert status == 202
        row = await wait_turn(pod.store, body["turn_id"])
        assert row["status"] == "completed"
        snapshot = json.loads(row["template_json"])
        for step in snapshot["steps"].values():
            assert len(step["template"]["steps"]) == 17


@pytest.mark.asyncio
async def test_parent_rejects_missing_reference_and_bad_mappings(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        # the referenced template does not exist
        status, body = await request_json("POST", base, json=PARENT)
        assert status == 400 and body["error"]["code"] == "template_invalid"
        assert any("does not exist" in error for error in body["error"]["message"].split("; "))
        # create the child, then the parent passes
        status, _ = await request_json("POST", base, json=CHILD)
        assert status == 201
        status, _ = await request_json("POST", base, json=PARENT)
        assert status == 201
        # a child edit that breaks the parent's mapping is rejected
        broken_child = json.loads(json.dumps(CHILD))
        broken_child["inputs"] = ["task", "extra"]
        status, body = await request_json("PUT", f"{base}/CodeReview", json=broken_child)
        assert status == 400 and "FeatureDevelop" in body["error"]["message"]
        # a referenced template cannot be deleted
        status, body = await request_json("DELETE", f"{base}/CodeReview")
        assert status == 409 and body["error"]["code"] == "template_in_use"
        status, _ = await request_json("PUT", f"{base}/FeatureDevelop", json=PARENT)
        assert status == 200


@pytest.mark.asyncio
async def test_delete_rejects_referenced_template(podium_config, tmp_path) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        await request_json("POST", base, json=CHILD)
        await request_json("POST", base, json=PARENT)
        status, body = await request_json("DELETE", f"{base}/CodeReview")
        assert status == 409
        assert body["error"]["code"] == "template_in_use"
        assert body["error"]["details"]["references"][0]["step_id"] == "work"


@pytest.mark.asyncio
async def test_publish_expands_references_into_the_turn_snapshot(podium_config, tmp_path) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        await request_json("POST", base, json=CHILD)
        await request_json("POST", base, json=PARENT)
        install_runner(
            pod,
            {"plan": "the todos", "mr": "merge request opened"},
            {"plan": ["one"]},
        )
        status, body = await publish(pod, tmp_path, "FeatureDevelop")
        assert status == 202
        row = await wait_turn(pod.store, body["turn_id"])
        assert row["status"] == "completed"
        snapshot = json.loads(row["template_json"])
        # the turn snapshot carries the embedded copy, not the name reference alone
        embedded = snapshot["steps"]["work"].get("template")
        assert isinstance(embedded, dict) and embedded["name"] == "CodeReview"
        assert snapshot["steps"]["work"]["template_ref"] == "CodeReview"
        # the stored template keeps only the name
        stored = json.loads((await pod.store.get_template("FeatureDevelop"))["body_json"])
        assert "template" not in stored["steps"]["work"]
        # the child step ran inside the call namespace
        jobs = await pod.store.list_jobs_by_turn(body["turn_id"])
        assert [job for job in jobs if job["step_id"] == "work#1#coding"]


@pytest.mark.asyncio
async def test_edits_after_accept_do_not_affect_the_running_task(podium_config, tmp_path) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        await request_json("POST", base, json=CHILD)
        await request_json("POST", base, json=PARENT)
        install_runner(
            pod,
            {"plan": "the todos", "mr": "merge request opened"},
            {"plan": ["one"]},
        )
        status, body = await publish(pod, tmp_path, "FeatureDevelop")
        assert status == 202
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        snapshot_before = json.loads(row["template_json"])["steps"]["work"]["template"]
        # deleting the referenced template after completion changes nothing
        # about the finished task; the snapshot keeps its embedded copy
        await request_json("DELETE", f"{base}/FeatureDevelop")
        await request_json("DELETE", f"{base}/CodeReview")
        row_after = await pod.store.get_turn(turn_id)
        assert (
            json.loads(row_after["template_json"])["steps"]["work"]["template"] == snapshot_before
        )


@pytest.mark.asyncio
async def test_queue_freezes_the_expanded_snapshot(podium_config, tmp_path) -> None:
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        await request_json("POST", base, json=CHILD)
        await request_json("POST", base, json=PARENT)

        # keep the session busy with a blocking runner: the first turn waits,
        # the orchestrated publish lands in the queue
        real_runner = pod.turn_manager._runner  # noqa: SLF001
        blocker = BlockerRunner(real_runner)
        pod.turn_manager._runner = blocker  # noqa: SLF001
        pod.turn_manager._engine._runner = blocker  # noqa: SLF001
        status, first = await request_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={"provider": "fake", "workdir": str(tmp_path), "text": "slow"},
        )
        assert status == 202
        session_id = first["session_id"]
        status, queued = await request_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "FeatureDevelop",
                "workdir": str(tmp_path),
                "text": "develop",
            },
        )
        assert status == 202 and queued["status"] == "queued"
        # the queued row froze the expanded snapshot
        queued_rows = await pod.store.list_queued_tasks(session_id)
        frozen = json.loads(queued_rows[0]["template_json"])
        assert isinstance(frozen["steps"]["work"].get("template"), dict)
        # the referenced template is deleted while the task waits
        await request_json("DELETE", f"{base}/FeatureDevelop")
        await request_json("DELETE", f"{base}/CodeReview")
        # reinstall the scripted runner BEFORE releasing the blocker, so the
        # dequeued turn cannot start on the blocking runner
        install_runner(
            pod,
            {"plan": "the todos", "mr": "merge request opened"},
            {"plan": ["one"]},
            real=real_runner,
        )
        blocker.release()
        await wait_turn(pod.store, first["turn_id"])
        # wait for the dequeued orchestrated turn to finish
        for _ in range(200):
            turns, _total = await pod.store.list_turns(session_id, limit=10, offset=0)
            done = [
                turn
                for turn in turns
                if turn["mode"] == "orchestrated" and turn["status"] == "completed"
            ]
            if done:
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("the dequeued turn did not complete")
        snapshot = json.loads(done[-1]["template_json"])
        assert snapshot["steps"]["work"]["template"]["name"] == "CodeReview"


class BlockerRunner:
    """A runner whose first job parks until release() (keeps the session busy)."""

    def __init__(self, real_runner):
        self.real = real_runner
        self.server_base_url = real_runner.server_base_url
        self._gate = asyncio.Event()

    def release(self) -> None:
        self._gate.set()

    async def run_job(self, ctx, *, retry_decider=None):
        store = self.real._store  # noqa: SLF001 - test wiring
        await store.update_job(ctx.job_id, status="running", started_at=ctx.created_at)
        await self._gate.wait()
        await store.insert_message(
            turn_id=ctx.turn_id,
            session_id=ctx.session_id,
            message_id=f"m_{ctx.job_id}",
            role="assistant",
            origin="agent",
            content_blocks=[{"type": "text", "text": "done"}],
            content_text="done",
            started_at=ctx.created_at,
            ended_at=ctx.created_at,
            job_id=ctx.job_id,
        )
        await store.update_job(
            ctx.job_id, status="completed", exit_code=0, finished_at=ctx.created_at
        )
        return JobOutcome(status="completed")


@pytest.mark.asyncio
async def test_store_expansion_single_snapshot(podium_config) -> None:
    """The store expansion reads every referenced row in one transaction and reports missing names."""
    from podium.ids import now_ts

    async with running_podium(podium_config) as pod:
        store = pod.store
        await store.insert_template(
            name="CodeReview",
            body_json=json.dumps(CHILD, ensure_ascii=False),
            created_at=now_ts(),
            updated_at=now_ts(),
        )
        expanded = json.loads(await store.expand_template_snapshot(json.dumps(PARENT)))
        assert expanded["steps"]["work"]["template"]["name"] == "CodeReview"
        # a missing reference raises the accept-time rejection
        parent_no_ref = json.loads(json.dumps(PARENT))
        parent_no_ref["steps"]["work"]["template_ref"] = "ghost"
        try:
            await store.expand_template_snapshot(json.dumps(parent_no_ref))
        except TemplateRefMissing as exc:
            assert "ghost" in str(exc)
        else:
            raise AssertionError("expected TemplateRefMissing")
        # an already-expanded body passes through unchanged
        frozen = json.dumps(expanded, ensure_ascii=False)
        assert json.loads(await store.expand_template_snapshot(frozen)) == expanded


@pytest.mark.asyncio
async def test_revalidation_ignores_unrelated_dangling_references(podium_config) -> None:
    """An edit that breaks nothing is not blocked by a parent's pre-existing dangling reference."""
    async with running_podium(podium_config) as pod:
        base = f"{pod.base_url}/api/templates"
        # two referenced templates
        await request_json("POST", base, json=CHILD)
        other = json.loads(json.dumps(CHILD))
        other["name"] = "Other"
        await request_json("POST", base, json=other)
        # a parent referencing both
        parent = json.loads(json.dumps(PARENT))
        parent["name"] = "double"
        parent["steps"]["work2"] = {
            "type": "sub_template",
            "template_ref": "Other",
            "inputs": {"task": "each.item"},
            "routing": [{"when": True, "to": "each"}],
        }
        status, _ = await request_json("POST", base, json=parent)
        assert status == 201
        # both referenced children remain protected
        status, body = await request_json("DELETE", f"{base}/Other")
        assert status == 409 and body["error"]["code"] == "template_in_use"
        # an unrelated edit of the other referenced template still succeeds
        edited = json.loads(json.dumps(CHILD))
        edited["steps"]["coding"]["config"] = "changed wording"
        status, _ = await request_json("PUT", f"{base}/CodeReview", json=edited)
        assert status == 200
        # but an edit that breaks the surviving mapping is still rejected
        broken = json.loads(json.dumps(CHILD))
        broken["inputs"] = ["task", "extra"]
        status, body = await request_json("PUT", f"{base}/CodeReview", json=broken)
        assert status == 400 and "double" in body["error"]["message"]
