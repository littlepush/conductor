"""turn step-total steps_total tests (W5 / G5).

Semantics (api.md §4.2b):
- m = the total number of steps in the template snapshot (including steps not yet executed; human steps
  count). The turn detail and the WS turn frame gain a steps_total field: for an orchestrated turn it is
  evaluated from the template_json snapshot at serialization time, for a simple turn it is always 1; no new
  database column is added; a template revision does not affect historical turns (snapshot semantics).
- n = the number of distinct executed steps: computed by the frontend from the jobs data — kind='step' jobs
  deduplicated by step_id (a formatter job is the format validation execution of a step and does not count
  as an independent step; multiple iterations / reworks of the same step count once). This file asserts the
  same semantics against real job rows.
"""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from conftest import make_session, running_podium, wait_turn_terminal
from podium.serializers import turn_to_api
from test_publish_orchestrated import TEMPLATE, ScriptedRunner, create_template, install_runner


class FormatAwareRunner(ScriptedRunner):
    """A runner that calls retry_decider: the formatter format-validation callback needs it to fire.

    The real JobRunner calls the decision callback after every job execution (format validation / fix rerun);
    the base ScriptedRunner does not, and the formatter scenarios must add it.
    """

    async def run_job(self, ctx, *, retry_decider=None):
        while True:
            outcome = await super().run_job(ctx, retry_decider=None)
            if retry_decider is None or not await retry_decider(ctx):
                return outcome
            ctx.format_retry_count += 1


class FlipSubmitRunner(FormatAwareRunner):
    """After the first review__formatter round, flip the submit value (需修改 → 通过):

    the first round loops review back to itself, the second round exits to manual
    (v3 has no per-rule budget, so the loop exit is driven by the submitted values)."""

    def __init__(self, real, outputs):
        super().__init__(real, outputs)
        self._flipped = False

    async def run_job(self, ctx, *, retry_decider=None):
        outcome = await super().run_job(ctx, retry_decider=retry_decider)
        if ctx.conversation == "review__formatter" and not self._flipped:
            self._flipped = True
            self.outputs["review__formatter"]["submit"] = "通过"
        return outcome


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        body = await resp.json()
        return resp.status, body


def executed_step_count(jobs: list[dict]) -> int:
    """The n semantics: kind='step' jobs deduplicated by step_id (same rule as the frontend)."""
    return len({j["step_id"] for j in jobs if j["kind"] == "step"})


# ---- serialization unit tests (the m semantics, no server) ----


def _turn_row(**overrides) -> dict:
    row = {
        "turn_id": "tn_x",
        "session_id": "cs_x",
        "status": "completed",
        "mode": "single",
        "template_name": None,
        "template_json": None,
        "usage_json": None,
        "open_tool_calls_json": None,
        "response_text": None,
    }
    row.update(overrides)
    return row


def test_simple_turn_steps_total_is_one() -> None:
    """A simple turn without a template snapshot: steps_total is always 1."""
    assert turn_to_api(_turn_row())["steps_total"] == 1


def test_orchestrated_steps_total_counts_snapshot_steps() -> None:
    """An orchestrated turn: steps_total = the total number of steps in the template snapshot (human steps included)."""
    template = {
        "name": "t",
        "version": 1,
        "entry": "a",
        "steps": {
            "a": {"provider": "fake", "config": "A"},
            "h": {"type": "human", "title": "确认"},
            "b": {"provider": "fake", "config": "B"},
        },
    }
    row = _turn_row(mode="orchestrated", template_json=json.dumps(template, ensure_ascii=False))
    assert turn_to_api(row)["steps_total"] == 3
    # template_json itself is still not returned (behavior before G5 unchanged)
    assert "template_json" not in turn_to_api(row)


def test_steps_total_falls_back_to_one_on_bad_snapshot() -> None:
    """Snapshot missing / illegal JSON / steps missing or empty: falls back to 1, serialization does not blow up."""
    assert turn_to_api(_turn_row(mode="orchestrated", template_json="{oops"))["steps_total"] == 1
    assert turn_to_api(_turn_row(mode="orchestrated", template_json='"str"'))["steps_total"] == 1
    assert turn_to_api(_turn_row(mode="orchestrated", template_json="{}"))["steps_total"] == 1
    empty_steps = json.dumps({"name": "t", "version": 1, "steps": {}}, ensure_ascii=False)
    assert (
        turn_to_api(_turn_row(mode="orchestrated", template_json=empty_steps))["steps_total"] == 1
    )


# ---- end-to-end: turn detail and WS turn frame ----


@pytest.mark.asyncio
async def test_orchestrated_detail_and_ws_frame_steps_total(podium_config, tmp_path) -> None:
    """Orchestrated turn: steps_total = the snapshot step count in both the detail and the WS turn frame."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "A 输出", "b": "B 输出"})
        session_id = await make_session(pod.store, default_provider="fake")
        session = aiohttp.ClientSession()
        ws = await session.ws_connect(f"ws://127.0.0.1:{pod.port}/ws/client")
        await ws.receive(timeout=5)  # hello
        await ws.send_str(json.dumps({"frame": "subscribe", "session_id": session_id}))
        await asyncio.wait_for(ws.receive(), timeout=5)  # sub_ack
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
        row = await wait_turn_terminal(pod.store, turn_id)
        assert row["status"] == "completed"
        # turn detail: steps_total = the snapshot step count (TEMPLATE has two steps)
        status, detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"
        )
        assert status == 200
        assert detail["steps_total"] == 2
        # the WS turn frame (pending / running / completed, the full lifecycle) carries the same value
        seen: list[int] = []
        try:
            while True:
                frame = await asyncio.wait_for(ws.receive(), timeout=1.0)
                if frame.type != aiohttp.WSMsgType.TEXT:
                    break
                data = json.loads(frame.data)
                if data.get("frame") == "turn" and data["turn_id"] == turn_id:
                    seen.append(data["turn"]["steps_total"])
        except TimeoutError:
            pass
        assert seen, "no turn frame received"
        assert all(v == 2 for v in seen)
        await ws.close()
        await session.close()


@pytest.mark.asyncio
async def test_simple_turn_detail_steps_total_is_one(podium_config, tmp_path) -> None:
    """Simple turn: the detail steps_total is always 1."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"text": "单一", "workdir": str(tmp_path)},
        )
        assert status == 202
        await wait_turn_terminal(pod.store, body["turn_id"])
        status, detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{body['turn_id']}"
        )
        assert status == 200
        assert detail["steps_total"] == 1


@pytest.mark.asyncio
async def test_steps_total_follows_snapshot_after_template_revise(podium_config, tmp_path) -> None:
    """After a template revision (PUT, version auto-increments): a new turn takes the new snapshot, an old turn's value is unchanged."""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "A", "b": "B"})
        session_id = await make_session(pod.store, default_provider="fake")
        status, first = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "demo-pipeline",
                "text": "第一版模板",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        first_turn = first["turn_id"]
        await wait_turn_terminal(pod.store, first_turn)
        # revision: add a step c, version auto-increments
        revised = {
            **TEMPLATE,
            "steps": {
                **TEMPLATE["steps"],
                "b": {**TEMPLATE["steps"]["b"], "routing": [{"when": True, "to": "c"}]},
                "c": {"provider": "fake", "config": "做 C"},
            },
        }
        status, _ = await http_json(
            "PUT", f"{pod.base_url}/api/templates/demo-pipeline", json=revised
        )
        assert status == 200
        status, second = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "demo-pipeline",
                "text": "第二版模板",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        second_turn = second["turn_id"]
        await wait_turn_terminal(pod.store, second_turn)
        # the old turn still holds the pre-revision snapshot (2 steps); the new turn has the new snapshot (3 steps)
        status, first_detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{first_turn}"
        )
        assert status == 200 and first_detail["steps_total"] == 2
        status, second_detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{second_turn}"
        )
        assert status == 200 and second_detail["steps_total"] == 3


# ---- the n semantics: kind='step' deduplicated by step_id (formatter and multiple iterations do not count) ----

LOOP_TEMPLATE = {
    "name": "review-loop",
    "entry": "review",
    "formatter": {"provider": "fake"},
    "deliverables": ["report"],
    "steps": {
        "review": {
            "provider": "fake",
            "config": "审查",
            "outputs": [
                {
                    "name": "verdict",
                    "format": {"type": "enum", "values": ["通过", "需修改"]},
                    "routing": [
                        {"when": "需修改", "to": "review"},
                        {"when": "otherwise", "to": "manual"},
                    ],
                },
                {"name": "report", "format": "origin"},
            ],
        },
        "manual": {"provider": "fake", "config": "人工汇报"},
    },
}


@pytest.mark.asyncio
async def test_step_progress_n_dedup_step_jobs(podium_config, tmp_path) -> None:
    """The n semantics: review iterates twice + formatter + manual — deduplicated n=2 (m=2).

    A formatter job is not an independent step; multiple iterations of the same step count once.
    """
    async with running_podium(podium_config) as pod:
        await create_template(pod, LOOP_TEMPLATE)
        scripted = FlipSubmitRunner(
            pod.turn_manager._runner,  # noqa: SLF001 - test wiring
            {
                "review": "初稿",
                "review__formatter": {"text": "格式化输出", "submit": "需修改"},
                "manual": "人工报告",
            },
        )
        pod.turn_manager._runner = scripted  # noqa: SLF001 - test wiring
        pod.turn_manager._engine._runner = scripted  # noqa: SLF001 - test wiring
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "review-loop",
                "text": "审查",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        turn_id = body["turn_id"]
        row = await wait_turn_terminal(pod.store, turn_id)
        assert row["status"] == "completed"
        status, detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"
        )
        assert status == 200
        jobs = detail["jobs"]
        # data shape: review iterates twice (two kind='step' jobs with the same step_id),
        # each round has one formatter job (whose step_id is also review)
        step_jobs = [j for j in jobs if j["kind"] == "step"]
        assert sorted((j["step_id"], j["iteration"]) for j in step_jobs) == [
            ("manual", 1),
            ("review", 1),
            ("review", 2),
        ]
        formatter_jobs = [j for j in jobs if j["kind"] == "formatter"]
        assert len(formatter_jobs) == 2
        # m = the total snapshot step count; n = kind='step' deduplicated by step_id
        assert detail["steps_total"] == 2
        assert executed_step_count(jobs) == 2
