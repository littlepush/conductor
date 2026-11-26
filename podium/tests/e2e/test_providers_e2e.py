"""Test providers e2e module."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import create_template_for_test, make_session, running_podium

E2E_DIR = Path(__file__).parent
FAKE_BATON_WS = E2E_DIR / "fake_baton_ws.py"
TURN_TIMEOUT = 60.0

PROVIDERS_PIPELINE = {
    "name": "providers-pipeline",
    "entry": "work",
    "final_response": {"artifact": "done.step_response"},
    "steps": {
        "work": {
            "providers": [{"provider": "kimi", "agent": "plan"}, {"provider": "codex"}],
            "config": "completed linden marsh teal blue",
            "routing": [{"when": True, "to": "done"}],
        },
        "done": {
            "provider": "fake",
            "config": "final summary",
        },
    },
}


@pytest.fixture
def orch_config(podium_config):
    return replace(podium_config, baton_exec=str(FAKE_BATON_WS))


def write_scripts(script_dir: Path, scripts: dict[str, list[dict]]) -> None:
    script_dir.mkdir(parents=True, exist_ok=True)
    for slot, rounds in scripts.items():
        (script_dir / f"{slot}.json").write_text(
            json.dumps({"rounds": rounds}, ensure_ascii=False), encoding="utf-8"
        )


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    import aiohttp

    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        return resp.status, await resp.json()


async def wait_turn_terminal(
    pod, session_id: str, turn_id: str, timeout: float = TURN_TIMEOUT
) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        status, detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"
        )
        assert status == 200
        if detail["status"] not in ("pending", "running"):
            return detail
        await asyncio.sleep(0.1)
    raise AssertionError(f"turn {turn_id} not in {timeout}s reach a terminal state")


@pytest.mark.asyncio
async def test_provider_switch_quota_error_then_continuation(orch_config, tmp_path) -> None:
    """Test that provider switch quota error then continuation."""
    script_dir = tmp_path / "providers-scripts"
    workdir = tmp_path / "providers-workdir"
    workdir.mkdir(parents=True, exist_ok=True)
    write_scripts(
        script_dir,
        {
            "work": [
                {
                    "write_file": "partial.txt",
                    "file_text": "partial result: bay grove dawn olive",
                    "exit_code": 4,
                    "stdout": "agent session setup failed: insufficient quota for provider kimi",
                },
                {
                    "verify_continuation": {"report_file": "continuation-report.json"},
                    "texts": [
                        "dawn ash ocean fern before iris marsh sand sky and sun iris wood birch directory, sun iris wood birch completed"
                    ],
                },
            ],
            "done": [{"texts": ["final summary completed"]}],
        },
    )

    async with running_podium(orch_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        status, resp = await create_template_for_test(pod, PROVIDERS_PIPELINE)
        assert status == 201, resp
        session_id = await make_session(pod.store, session_id="cs_providers")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "providers-pipeline",
                "text": "please pond birch cloud meadow task",
                "workdir": str(workdir),
            },
        )
        assert status == 202, body
        turn_id = body["turn_id"]

        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed", detail.get("error_message")

        assert detail["provider"] == "kimi"

        assert detail["response"] == "final summary completed"

        jobs = (
            await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs")
        )[1]["items"]
        assert [job["step_id"] for job in jobs] == ["work", "work", "done"]
        first, second, done_job = jobs

        assert first["provider"] == "kimi" and first["status"] == "error"
        assert first["attempt_no"] == 1 and first["previous_job_id"] is None
        assert "insufficient quota" in (first["error_message"] or "")
        assert second["provider"] == "codex" and second["status"] == "completed"
        assert second["attempt_no"] == 2 and second["previous_job_id"] == first["job_id"]
        assert done_job["status"] == "completed"

        status, arts = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts"
        )
        by_name = {item["name"]: item["content"] for item in arts["items"]}
        assert (
            by_name["work.step_response"]
            == "dawn ash ocean fern before iris marsh sand sky and sun iris wood birch directory, sun iris wood birch completed"
        )
        assert "partial result" not in by_name["work.step_response"]

        stored = await pod.store.get_job(second["job_id"])
        prompt_json = stored["prompt_json"]
        assert "# Continuation Note" in prompt_json
        assert f"Its job ID is {first['job_id']}" in prompt_json
        assert f"/api/sessions/{session_id}/turns/{turn_id}/jobs/{first['job_id']}" in prompt_json

        stored_first = await pod.store.get_job(first["job_id"])
        assert "# Continuation Note" not in stored_first["prompt_json"]

        report = json.loads((workdir / "continuation-report.json").read_text(encoding="utf-8"))
        assert report["found_note"] is True
        assert report["previous_job_id"] == first["job_id"]
        assert len(report["checks"]) == 2

        turn_path = f"/api/sessions/{session_id}/turns/{turn_id}"
        job_path = f"{turn_path}/jobs/{first['job_id']}"
        turn_check = next(item for item in report["checks"] if item["path"].endswith(turn_path))
        job_check = next(item for item in report["checks"] if item["path"].endswith(job_path))
        assert turn_check["http_status"] == 200
        assert job_check["http_status"] == 200
        assert job_check["provider"] == "kimi"
        assert job_check["job_status"] == "error"
        assert job_check["attempt_no"] == 1
        assert "partial.txt" in report["workdir_files"]

        assert (workdir / "partial.txt").read_text(
            encoding="utf-8"
        ) == "partial result: bay grove dawn olive"
