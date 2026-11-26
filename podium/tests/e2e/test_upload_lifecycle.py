"""W11 e2e: attachment upload -> ownership rewrite at publish time -> the staging / session-directory lifecycle.

The assertion style matches W3 (test_attachment_hint.py): every delivered prompt is asserted verbatim against the
file the fake baton wrote; the job-row prompt_json is queried directly through the store; the turn-row prompt_json
and messages are asserted through the store / the history API (the only W11 exception: all three places
consistently use the rewritten uri).

Coverage (plan §9 T12):
- Simple turn: upload (multiple files) -> the publish references the staged uri -> the files move into
  uploads/sessions/<sid>/ and the staging entry is emptied and removed; the turn row / messages / delivered blocks
  are rewritten consistently in all three places; the W3 appended section references the final path (an ordering
  assertion that the rewrite precedes the assembly);
- Orchestrated turn: the same publish-kernel ownership rewrite (the step delivery and the history are consistent in
  all three places);
- Referencing a missing staged file -> 400 bad_request (the message names the file, and no row is written);
- The symmetric queue-dequeue case: the prompt references a staged attachment at enqueue time (the queue item keeps
  the original uri) -> the ownership rewrite takes effect the same way at the dequeued publish (the appended section
  references the final path).
"""

from __future__ import annotations

import json
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium
from e2e.test_attachment_hint import http_json, wait_for, wait_turn
from e2e.test_c6_bridge import env_hint, read_prompt, write_scripts_local
from e2e.test_orchestration_e2e import create_template, get_jobs, orch_config
from podium.conductor.renderer import async_work_rule_block
from podium.textutil import ATTACHMENT_HINT_HEADER, ATTACHMENT_HINT_LEAD
from podium.uploads import UploadStore

ORCH_UPLOAD = {
    "name": "orch-upload",
    "entry": "a",
    "steps": {"a": {"provider": "fake", "config": "do A"}},
}


def uploads_store(config) -> UploadStore:
    return UploadStore(Path(config.home) / "uploads")


async def upload_files(pod, fields: list[tuple[str, bytes, str]]) -> dict:
    """POST /api/uploads (multipart) -> the 201 response body."""
    data = aiohttp.FormData()
    for name, content, filename in fields:
        data.add_field(name, content, filename=filename)
    status, body = await http_json("POST", f"{pod.base_url}/api/uploads", data=data)
    assert status == 201, body
    return body


async def publish_blocks(pod, session_id: str, workdir: Path, body: dict) -> tuple[int, dict]:
    return await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={"workdir": str(workdir), **body},
    )


async def get_user_message(pod, session_id: str, turn_id: str) -> dict:
    """The turn's last origin=podium user message (history API)."""
    status, msgs = await http_json(
        "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
    )
    assert status == 200
    users = [m for m in msgs["items"] if m["role"] == "user" and m["origin"] == "podium"]
    assert users, "missing user message"
    return users[-1]


async def find_turn_by_blocks_async(store, session_id: str, blocks: list[dict]):
    """Find the turn row by the prompt blocks (after JSON normalization); None if absent."""
    wanted = json.dumps(blocks, ensure_ascii=False)
    rows, _ = await store.list_turns(session_id, 50, 0)
    for row in rows:
        if row["prompt_json"] == wanted:
            return row
    return None


# ---- Simple turn: upload -> publish -> ownership rewrite + three-place consistency + the assembled section referencing the final path ----


@pytest.mark.asyncio
async def test_simple_turn_upload_claims_and_rewrites(podium_config, tmp_path) -> None:
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"main": [{"texts": ["fog moss elm pine read attachment"]}]})
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        # Upload two files in one request (one staging entry per request)
        uploaded = await upload_files(
            pod,
            [("f1", b"dawn harbor ocean cliff", "notes.txt"), ("f2", b"PDF", "spec.pdf")],
        )
        notes_uri, spec_uri = (item["uri"] for item in uploaded["items"])
        staging_entry = Path(notes_uri.removeprefix("file://")).parent
        blocks = [
            {"type": "resource_link", "uri": notes_uri},
            {"type": "resource_link", "uri": spec_uri},
            {"type": "text", "text": "read attachment"},
        ]
        status, body = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake", "prompt": blocks}
        )
        assert status == 202, body
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"

        # Ownership: the files move into the session directory, and the staging entry is emptied and removed
        store = uploads_store(podium_config)
        session_dir = store.sessions_dir / session_id
        final_notes = (session_dir / "notes.txt").resolve().as_uri()
        final_spec = (session_dir / "spec.pdf").resolve().as_uri()
        assert (session_dir / "notes.txt").read_bytes() == b"dawn harbor ocean cliff"
        assert (session_dir / "spec.pdf").read_bytes() == b"PDF"
        assert not staging_entry.exists()

        # Three-place consistency: the turn row / messages use the rewritten uri (the only W11 exception)
        rewritten = [
            {"type": "resource_link", "uri": final_notes},
            {"type": "resource_link", "uri": final_spec},
            {"type": "text", "text": "read attachment"},
        ]
        row = await pod.store.get_turn(turn_id)
        assert json.loads(row["prompt_json"]) == rewritten
        message = await get_user_message(pod, session_id, turn_id)
        assert message["content"] == rewritten

        # The delivered blocks = the rewritten blocks + the appended section + the
        # environment hint; the appended section references the final path (the rewrite precedes the W3 assembly)
        hint = {
            "type": "text",
            "text": f"{ATTACHMENT_HINT_HEADER}\n{ATTACHMENT_HINT_LEAD}"
            f"\n- {final_notes}\n- {final_spec}",
        }
        dispatched = read_prompt(prompt_dir, "main")
        assert dispatched == [
            *rewritten,
            hint,
            async_work_rule_block(),
            env_hint(pod, session_id, turn_id),
        ]
        jobs = await get_jobs(pod, session_id, turn_id)
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched


# ---- Orchestrated turn: the same ownership-rewrite kernel ----


@pytest.mark.asyncio
async def test_orchestrated_turn_upload_claims(podium_config, tmp_path) -> None:
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"a": [{"texts": ["orchestration completed"]}]})
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, ORCH_UPLOAD)
        session_id = await make_session(pod.store, default_provider="fake")
        uploaded = await upload_files(pod, [("f", b"fog river glade stone", "orch.txt")])
        staging_uri = uploaded["items"][0]["uri"]
        blocks = [
            {"type": "resource_link", "uri": staging_uri},
            {"type": "text", "text": "follow template spring pine cloud cliff"},
        ]
        status, body = await publish_blocks(
            pod, session_id, tmp_path, {"conductor_template": "orch-upload", "prompt": blocks}
        )
        assert status == 202, body
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"

        store = uploads_store(podium_config)
        final_uri = (store.sessions_dir / session_id / "orch.txt").resolve().as_uri()
        assert (
            store.sessions_dir / session_id / "orch.txt"
        ).read_bytes() == b"fog river glade stone"
        # Three-place consistency
        rewritten = [
            {"type": "resource_link", "uri": final_uri},
            {"type": "text", "text": "follow template spring pine cloud cliff"},
        ]
        row = await pod.store.get_turn(turn_id)
        assert json.loads(row["prompt_json"]) == rewritten
        message = await get_user_message(pod, session_id, turn_id)
        assert message["content"] == rewritten
        # The step delivery = the four-section initial text block + the appended section (referencing the final path)
        # + the environment hint (step line); the user-input section is rendered with the rewritten uri
        dispatched = read_prompt(prompt_dir, "a")
        assert len(dispatched) == 4
        assert dispatched[0]["text"].startswith(
            f"# Current Turn Input\n{final_uri}\nfollow template spring pine cloud cliff"
        )
        assert dispatched[1] == {
            "type": "text",
            "text": f"{ATTACHMENT_HINT_HEADER}\n{ATTACHMENT_HINT_LEAD}\n- {final_uri}",
        }
        assert dispatched[2] == async_work_rule_block()
        assert dispatched[3] == env_hint(
            pod, session_id, turn_id, step_id="a", turn_number=1, job_number=1
        )
        jobs = await get_jobs(pod, session_id, turn_id)
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched


# ---- Referencing a missing staged file -> 400 ----


@pytest.mark.asyncio
async def test_publish_missing_staging_file_400(podium_config, tmp_path) -> None:
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"main": [{"texts": ["does not pine ash olive reed"]}]})
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        uploaded = await upload_files(pod, [("f", b"content", "ghost.txt")])
        staging_path = Path(uploaded["items"][0]["uri"].removeprefix("file://"))
        # Simulate a timeout cleanup / being taken by another session: the staged file disappears
        staging_path.unlink()
        status, body = await publish_blocks(
            pod,
            session_id,
            tmp_path,
            {
                "provider": "fake",
                "prompt": [
                    {"type": "resource_link", "uri": uploaded["items"][0]["uri"]},
                    {"type": "text", "text": "read attachment"},
                ],
            },
        )
        assert status == 400
        assert body["error"]["code"] == "bad_request"
        assert "ghost.txt" in body["error"]["message"]
        # Nothing is written: no turn, no message
        turns, _ = await pod.store.list_turns(session_id, 50, 0)
        assert turns == []


# ---- The symmetric queue-dequeue case ----


@pytest.mark.asyncio
async def test_queue_dequeue_claims_staging_attachment(podium_config, tmp_path) -> None:
    """B (fake2), whose prompt references a staged attachment, is enqueued while A (fake) is running:
    the queue item keeps the original uri while queued; A completes -> B dequeues and publishes, and the ownership
    rewrite takes effect the same way (the appended section references the final path, and the turn row / messages /
    delivered blocks are consistent in all three places)."""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(
        prompt_dir,
        {
            "main": [
                {"sleep": 3, "texts": ["A work result"], "message_id_prefix": "msga-"},
                {"texts": ["B read attachment"], "message_id_prefix": "msgb-"},
            ]
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        status, a = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake", "text": "taskA"}
        )
        assert status == 202 and a["status"] == "pending"

        uploaded = await upload_files(pod, [("f", b"reed leaf elm dune", "queued.txt")])
        staging_uri = uploaded["items"][0]["uri"]
        blocks_b = [
            {"type": "resource_link", "uri": staging_uri},
            {"type": "text", "text": "taskB"},
        ]
        status, b = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake2", "prompt": blocks_b}
        )
        assert status == 202 and b["status"] == "queued"
        # Reverse assertion: the queue item keeps the user's original blocks while queued (including the staged uri, neither rewritten nor assembled)
        status, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert status == 200
        assert listing["items"][0]["prompt"] == blocks_b

        row_a = await wait_turn(pod.store, a["turn_id"])
        assert row_a["status"] == "completed"

        store = uploads_store(podium_config)
        final_uri = (store.sessions_dir / session_id / "queued.txt").resolve().as_uri()
        rewritten_b = [
            {"type": "resource_link", "uri": final_uri},
            {"type": "text", "text": "taskB"},
        ]
        turn_b = await wait_for(
            lambda: find_turn_by_blocks_async(pod.store, session_id, rewritten_b)
        )
        row_b = await wait_turn(pod.store, turn_b["turn_id"])
        assert row_b["status"] == "completed"

        # The dequeued publish: the ownership rewrite takes effect (the files have moved into the session directory)
        assert (
            store.sessions_dir / session_id / "queued.txt"
        ).read_bytes() == b"reed leaf elm dune"
        assert not Path(staging_uri.removeprefix("file://")).exists()
        # Delivery: B is bridged (fake->fake2) = the bridged text block + the appended section
        # (referencing the final path) + the environment hint
        dispatched = read_prompt(prompt_dir, "main")
        assert len(dispatched) == 4
        assert dispatched[0]["text"].startswith("# User Input\ntaskB")
        assert "# Result Of The Previous Turn\nA work result" in dispatched[0]["text"]
        assert dispatched[1] == {
            "type": "text",
            "text": f"{ATTACHMENT_HINT_HEADER}\n{ATTACHMENT_HINT_LEAD}\n- {final_uri}",
        }
        assert dispatched[2] == async_work_rule_block()
        assert dispatched[3] == env_hint(pod, session_id, turn_b["turn_id"], provider="fake2")
        # Three-place consistency
        jobs = await get_jobs(pod, session_id, turn_b["turn_id"])
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched
        row = await pod.store.get_turn(turn_b["turn_id"])
        assert json.loads(row["prompt_json"]) == rewritten_b
        message = await get_user_message(pod, session_id, turn_b["turn_id"])
        assert message["content"] == rewritten_b
