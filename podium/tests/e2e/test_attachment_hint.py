"""W3: attachment paths appended into the prompt e2e (docs/api.md §10.4 definition finalized).

Assertion style: every delivered prompt is asserted verbatim against the prompt blocks the fake baton wrote to
disk; the job-row / turn-row prompt_json is queried directly through the store (the full job text does not enter
an API frame, §4.2c); messages are asserted through the history API.

Since the execution-environment-hint injection, every delivered prompt additionally ends with the environment
hint block; the expected block is built with renderer.environment_hint_block against the same identity fields
(the in-test pod's base_url equals the server-side server_base_url), keeping the assertions verbatim.

Coverage (plan §5.3 / §9 T3):
- Simple turn (no bridging): the delivery = the original blocks + the appended section + the environment hint;
  resource_link blocks are kept as-is; the job-row prompt_json = the full delivered text; the turn row and
  messages record the user's original blocks;
- Simple turn (bridged): the delivery = the bridged text block + the appended section + the environment hint
  (independent blocks, not merged into the bridged text);
- Orchestrated turn: the delivery = the four-section initial text block + the appended section + the environment
  hint (carrying the step line; delivered only with the initial block list);
- The queue-dequeue path: enqueueing with an attachment -> the dequeued delivery contains the appended section
  and the environment hint (while queued, the queue item's prompt is still the user's original blocks — a
  reverse assertion);
- The format-retry correction prompt carries the environment hint but not the appended section (same-job
  continuation; the agent has already read the attachment);
- The no-attachment equivalence regression: with no attachments no attachment section is produced (only the
  environment hint is appended).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium
from e2e.test_c6_bridge import read_prompt, write_scripts_local
from e2e.test_orchestration_e2e import create_template, get_jobs, orch_config
from podium.conductor.engine import SUBMIT_MISSING_HINT
from podium.conductor.renderer import async_work_rule_block, environment_hint_block
from podium.textutil import ATTACHMENT_HINT_HEADER, ATTACHMENT_HINT_LEAD

NOTES_URI = "file:///abs/path/to/notes.txt"
ORIGINAL_BLOCKS = [
    {"type": "resource_link", "uri": NOTES_URI, "name": "notes.txt"},
    {"type": "text", "text": "read maple cliff lake vale"},
]
EXPECTED_HINT_BLOCK = {
    "type": "text",
    "text": f"{ATTACHMENT_HINT_HEADER}\n{ATTACHMENT_HINT_LEAD}\n- {NOTES_URI}",
}


def env_hint(
    pod,
    session_id: str,
    turn_id: str,
    *,
    provider: str = "fake",
    step_id: str | None = None,
    turn_number: int | None = None,
    job_number: int | None = None,
    previous_job_step_id: str | None = None,
) -> dict:
    """The expected environment hint block for this pod instance (verbatim-assertion helper)."""
    return environment_hint_block(
        session_id=session_id,
        turn_id=turn_id,
        provider=provider,
        server_base_url=pod.base_url,
        step_id=step_id,
        turn_number=turn_number,
        job_number=job_number,
        previous_job_step_id=previous_job_step_id,
    )


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        return resp.status, await resp.json()


async def wait_turn(store, turn_id: str) -> dict:
    for _ in range(300):
        row = await store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.1)
    raise AssertionError("turn did not reach a terminal state before the deadline")


async def wait_for(check, timeout: float = 20.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        result = await check()
        if result:
            return result
        if loop.time() > deadline:
            raise AssertionError("fern birch shore sand")
        await asyncio.sleep(0.1)


async def find_turn_by_blocks(store, session_id: str, blocks: list[dict]) -> dict | None:
    """Find the turn row by the user's original blocks (after JSON normalization); None if absent."""
    wanted = json.dumps(blocks, ensure_ascii=False)
    turns, _ = await store.list_turns(session_id, 50, 0)
    for row in turns:
        if row["prompt_json"] == wanted:
            return row
    return None


async def publish_blocks(pod, session_id: str, workdir: Path, body: dict) -> dict:
    status, resp = await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={"workdir": str(workdir), **body},
    )
    assert status == 202, resp
    return resp


async def assert_history_keeps_original(pod, session_id: str, turn_id: str) -> None:
    """The history definition: the turn-row prompt_json and the messages' user messages are both the user's original blocks."""
    row = await pod.store.get_turn(turn_id)
    assert json.loads(row["prompt_json"]) == ORIGINAL_BLOCKS
    status, msgs = await http_json(
        "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
    )
    assert status == 200
    user_messages = [m for m in msgs["items"] if m["role"] == "user" and m["origin"] == "podium"]
    assert user_messages, "missing user message"
    assert user_messages[-1]["content"] == ORIGINAL_BLOCKS


# ---- Simple turn (no bridging) ----


@pytest.mark.asyncio
async def test_simple_turn_with_attachment(podium_config, tmp_path) -> None:
    """A simple turn with an attachment: the delivery = the original blocks + the appended section (resource_link
    kept as-is); the job row = the full delivered text; the turn row / messages = the user's original blocks."""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"main": [{"texts": ["fog moss elm pine read attachment"]}]})
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        body = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake", "prompt": ORIGINAL_BLOCKS}
        )
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        # Delivery: the original blocks are kept as-is + the appended section + the environment hint
        dispatched = read_prompt(prompt_dir, "main")
        assert dispatched == [
            *ORIGINAL_BLOCKS,
            EXPECTED_HINT_BLOCK,
            async_work_rule_block(),
            env_hint(pod, session_id, turn_id),
        ]
        # The job-row prompt_json = the full delivered text
        jobs = await get_jobs(pod, session_id, turn_id)
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched
        # The turn row and messages record the user's original blocks
        await assert_history_keeps_original(pod, session_id, turn_id)


@pytest.mark.asyncio
async def test_simple_turn_without_attachment_verbatim(podium_config, tmp_path) -> None:
    """The no-attachment equivalence regression: no attachment section is produced; the delivery is the user's
    single text block + the environment hint."""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"main": [{"texts": ["received"]}]})
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        body = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake", "text": "plain text input"}
        )
        await wait_turn(pod.store, body["turn_id"])
        dispatched = read_prompt(prompt_dir, "main")
        assert dispatched == [
            {"type": "text", "text": "plain text input"},
            async_work_rule_block(),
            env_hint(pod, session_id, body["turn_id"]),
        ]
        jobs = await get_jobs(pod, session_id, body["turn_id"])
        assert [(job["seq"], job["step_id"]) for job in jobs] == [(1, "_main")]
        assert "* Previous job in this turn:" not in dispatched[-1]["text"]


# ---- Simple turn (bridged) ----


@pytest.mark.asyncio
async def test_bridge_turn_with_attachment(podium_config, tmp_path) -> None:
    """single(A)->single(B) bridging + an attachment: the delivery = the bridged text block + the appended section
    (an independent block, not merged into the bridged text); the history still records the user's original blocks."""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(
        prompt_dir,
        {
            "main": [
                {"texts": ["A work result"], "message_id_prefix": "msga-"},
                {"texts": ["B read attachment"], "message_id_prefix": "msgb-"},
            ]
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        first = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake", "text": "moon pine fir cedar input"}
        )
        await wait_turn(pod.store, first["turn_id"])
        body = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake2", "prompt": ORIGINAL_BLOCKS}
        )
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        dispatched = read_prompt(prompt_dir, "main")
        # The bridged text block comes first; the appended section and the environment
        # hint are independent text blocks (not merged into the bridged text)
        assert len(dispatched) == 4
        assert dispatched[1] == EXPECTED_HINT_BLOCK
        assert dispatched[2] == async_work_rule_block()
        assert dispatched[3] == env_hint(pod, session_id, turn_id, provider="fake2")
        bridge_text = dispatched[0]["text"]
        assert bridge_text.startswith("# User Input\nread maple cliff lake vale")
        assert "# Result Of The Previous Turn\nA work result" in bridge_text
        # The appended section is not merged into the bridged text
        assert ATTACHMENT_HINT_HEADER not in bridge_text
        # The job row = the full delivered text; the history = the user's original blocks
        jobs = await get_jobs(pod, session_id, turn_id)
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched
        await assert_history_keeps_original(pod, session_id, turn_id)


# ---- Orchestrated turn ----

ORCH_SIMPLE = {
    "name": "orch-att",
    "entry": "a",
    "steps": {"a": {"provider": "fake", "config": "do A"}},
}


@pytest.mark.asyncio
async def test_orchestrated_turn_with_attachment(podium_config, tmp_path) -> None:
    """An orchestrated turn with an attachment: the delivery = the four-section initial text block + the appended
    section; the job row = the full delivered text; the turn row / messages = the user's original blocks."""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"a": [{"texts": ["orchestration completed"]}]})
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, ORCH_SIMPLE)
        session_id = await make_session(pod.store, default_provider="fake")
        body = await publish_blocks(
            pod,
            session_id,
            tmp_path,
            {"conductor_template": "orch-att", "prompt": ORIGINAL_BLOCKS},
        )
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        dispatched = read_prompt(prompt_dir, "a")
        # The initial block = a single text block (the four-section form); the appended
        # section and the environment hint (carrying the step line) follow as independent text blocks
        assert len(dispatched) == 4
        assert dispatched[1] == EXPECTED_HINT_BLOCK
        assert dispatched[2] == async_work_rule_block()
        assert dispatched[3] == env_hint(
            pod, session_id, turn_id, step_id="a", turn_number=1, job_number=1
        )
        step_text = dispatched[0]["text"]
        # The user-input section is rendered in block order (the resource_link is rendered as a file:// path line)
        assert step_text.startswith(
            "# Current Turn Input\nfile:///abs/path/to/notes.txt\nread maple cliff lake vale"
        )
        assert step_text.endswith("# What You Are To Do\ndo A")
        jobs = await get_jobs(pod, session_id, turn_id)
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched
        await assert_history_keeps_original(pod, session_id, turn_id)


# ---- Format-retry rerun: the correction prompt has no appended section ----

MARKER_TEMPLATE = {
    "name": "marker-fix",
    "entry": "a",
    "steps": {
        "a": {
            "provider": "fake",
            "config": "do A",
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
                {"when": [{"output": "verdict", "op": "match", "value": "approve"}], "to": "end"},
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
        }
    },
}


@pytest.mark.asyncio
async def test_correction_rerun_prompt_without_attachment(podium_config, tmp_path) -> None:
    """An orchestrated turn with an attachment + a formatter job whose first round misses the submit -> correction
    rerun: the rerun's prompt = the correction prompt + the environment hint (no appended section — the same slot
    continues, and the agent has already read the attachment); the step job's prompt_json is still the initial
    full delivered text."""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(
        prompt_dir,
        {
            "a": [{"texts": ["original reply"]}],
            "a__formatter": [
                {"texts": ["iris bay spring fern with submit"], "submit": None},
                {"texts": ["plum forest cloud pine submit"], "submit": "approve"},
            ],
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, MARKER_TEMPLATE)
        session_id = await make_session(pod.store, default_provider="fake")
        body = await publish_blocks(
            pod,
            session_id,
            tmp_path,
            {"conductor_template": "marker-fix", "prompt": ORIGINAL_BLOCKS},
        )
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        # The last prompt written to the formatter slot = the correction prompt of the rerun:
        # the correction-prompt text block + the environment hint (step line = the owning step),
        # without the appended section
        last_prompt = read_prompt(prompt_dir, "a__formatter")
        assert last_prompt == [
            {"type": "text", "text": SUBMIT_MISSING_HINT},
            async_work_rule_block(),
            env_hint(
                pod,
                session_id,
                turn_id,
                step_id="a",
                turn_number=1,
                job_number=2,
                previous_job_step_id="a",
            ),
        ]
        assert ATTACHMENT_HINT_HEADER not in SUBMIT_MISSING_HINT
        # The step job's prompt_json is still the initial full delivered text (the appended section is delivered only with
        # the initial block list, and the correction prompt only enters prompt_history_json)
        jobs = await get_jobs(pod, session_id, turn_id)
        step_job_row = await pod.store.get_job(jobs[0]["job_id"])
        dispatched = json.loads(step_job_row["prompt_json"])
        assert dispatched[1] == EXPECTED_HINT_BLOCK
        assert jobs[0]["format_retry_count"] == 0
        assert jobs[1]["kind"] == "formatter"
        assert jobs[1]["format_retry_count"] == 1
        await assert_history_keeps_original(pod, session_id, turn_id)


# ---- The queue-dequeue path ----


@pytest.mark.asyncio
async def test_queue_dequeue_with_attachment(podium_config, tmp_path) -> None:
    """B (fake2) with an attachment is enqueued while A (fake) is running -> A completes -> B dequeues and executes:
    the delivery contains the appended section (B takes the bridging branch: the bridged text block + the appended
    section); while queued, the queue item's prompt is still the user's original blocks (no assembled content, a
    reverse assertion)."""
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
        a = await publish_blocks(pod, session_id, tmp_path, {"provider": "fake", "text": "taskA"})
        assert a["status"] == "pending"
        b = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake2", "prompt": ORIGINAL_BLOCKS}
        )
        assert b["status"] == "queued"
        # Reverse assertion: the queue item's prompt = the user's original blocks (no appended section)
        status, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert status == 200
        assert listing["items"][0]["prompt"] == ORIGINAL_BLOCKS
        # A completes naturally -> B dequeues and executes
        row_a = await wait_turn(pod.store, a["turn_id"])
        assert row_a["status"] == "completed"
        turn_b = await wait_for(lambda: find_turn_by_blocks(pod.store, session_id, ORIGINAL_BLOCKS))
        row_b = await wait_turn(pod.store, turn_b["turn_id"])
        assert row_b["status"] == "completed"
        # The dequeued delivery contains the appended section: B is bridged (fake->fake2) =
        # the bridged text block + the appended section + the environment hint
        dispatched = read_prompt(prompt_dir, "main")
        assert len(dispatched) == 4
        assert dispatched[1] == EXPECTED_HINT_BLOCK
        assert "# Result Of The Previous Turn\nA work result" in dispatched[0]["text"]
        assert dispatched[2] == async_work_rule_block()
        assert dispatched[3] == env_hint(pod, session_id, row_b["turn_id"], provider="fake2")
        # The job row = the full delivered text; the history = the user's original blocks
        jobs = await get_jobs(pod, session_id, row_b["turn_id"])
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched
        await assert_history_keeps_original(pod, session_id, row_b["turn_id"])
