"""Queue e2e (design doc §8.1 Q5: the four paths of the real baton protocol chain).

- The main path: B is enqueued over HTTP while A is running -> A completes naturally -> B executes automatically and
  its delivered prompt is in the bridged format (containing A's response_text — verifying that the get_last_turn
  semantics are transparent through the queue); while queued, the B item's prompt from GET /queue is the user's
  original input (no bridging / assembled content — a reverse assertion);
- The preemption path: run_now -> A cancelled -> the selected item (not the head) executes first;
- The withdrawal path: after a DELETE and A completes, what executes at the head is not the withdrawn item;
- The restart path: queued rows are persisted in the database (D-Q2); after a restart, the startup drain executes the
  head automatically (the enqueue action is covered by the main path; this path verifies the restart semantics).

The assertion style matches C6: every delivered prompt is asserted verbatim against what the fake baton
(fake_baton_ws) wrote to disk.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import aiohttp
import pytest

from conftest import find_turn_by_prompt, make_session, running_podium
from e2e.test_c6_bridge import read_prompt, write_scripts_local
from e2e.test_orchestration_e2e import orch_config


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        if resp.status == 204:
            return resp.status, {}
        return resp.status, await resp.json()


async def post_turn(pod, session_id: str, provider: str, workdir: Path, text: str) -> dict:
    status, body = await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={"provider": provider, "text": text, "workdir": str(workdir)},
    )
    assert status == 202, body
    return body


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


# ---- Main path: enqueue while busy -> natural completion -> the head executes automatically with bridging transparency ----


@pytest.mark.asyncio
async def test_enqueue_then_auto_dequeue_with_bridge(podium_config, tmp_path) -> None:
    """B (fake2) is enqueued while A (fake) is running -> A completes naturally -> B executes automatically;
    B's delivered prompt is in the bridged format (containing A's response_text); while queued, the B item's prompt
    in the queue is the user's original input."""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    # The slot script's rounds share one counter: A uses round 1 (sleeping 3 seconds to simulate being in flight), B uses round 2
    write_scripts_local(
        prompt_dir,
        {
            "main": [
                {"sleep": 3, "texts": ["A work result"]},
                {"texts": ["B work result"], "message_id_prefix": "msgb-"},
            ]
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        # A: starts executing directly (the 202 pending form)
        a = await post_turn(pod, session_id, "fake", tmp_path, "first round input")
        assert a["status"] == "pending"
        # Enqueueing B while A is running: the 202 queued form
        b = await post_turn(pod, session_id, "fake2", tmp_path, "taskB")
        assert b["status"] == "queued"
        assert b["queue_id"].startswith("qu_")

        # Reverse assertion: the B item's prompt in the queue = the user's original input (no bridging / assembled content)
        status, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert status == 200
        assert listing["total"] == 1
        assert listing["items"][0]["prompt"] == [{"type": "text", "text": "taskB"}]
        assert "A work result" not in listing["items"][0]["prompt"][0]["text"]

        # A completes naturally -> the head B executes automatically
        row_a = await wait_turn(pod.store, a["turn_id"])
        assert row_a["status"] == "completed"
        turn_b = await wait_for(lambda: find_turn_by_prompt(pod.store, session_id, "taskB"))
        row_b = await wait_turn(pod.store, turn_b["turn_id"])
        assert row_b["status"] == "completed"
        # The queue is drained
        _, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert listing["total"] == 0

        # Bridging transparency: B's delivered prompt contains the user input + A's response_text (get_last_turn
        # returns the just-finished A; queued rows are not in the turns table)
        prompt = read_prompt(prompt_dir, "main")
        text = prompt[0]["text"]
        assert "taskB" in text  # the user's original input
        assert "A work result" in text  # the previous turn's (A) final response
        # The bridged-format details (the full shape of the four-section headings and the assembly order) are
        # governed by the C6 cases (e2e/test_c6_bridge.py); here only the content sourcing is verified
        assert (
            "# User Input" in text
            and "# Result Of The Previous Turn" in text
            and "# Background Note" in text
        )


# ---- Preemption path: run_now -> A cancelled -> the selected item (not the head) executes first ----


@pytest.mark.asyncio
async def test_run_now_preempts_running_turn(podium_config, tmp_path) -> None:
    """A is running with the queue [X, Y]: run(Y) -> A cancelled -> Y (not the head) executes first,
    and X executes after Y reaches a terminal state."""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    # The round-to-turn correspondence: the slot script counts one round consumed per baton process exactly, and
    # A's cancel wrap-up (emitting turn_finished(cancelled)) does not consume an extra script round —
    # that is, A = round 1, Y = round 2, X = round 3. The result assertions below pin down this correspondence
    # so the "baton runs an extra / missing round after the cancel" behavior assumption cannot be masked.
    write_scripts_local(
        prompt_dir,
        {
            "main": [
                {"sleep": 10, "texts": ["A work result"]},
                {"texts": ["Y work result"]},
                {"texts": ["X work result"]},
            ]
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        a = await post_turn(pod, session_id, "fake", tmp_path, "first round input")
        x = await post_turn(pod, session_id, "fake", tmp_path, "taskX")
        y = await post_turn(pod, session_id, "fake2", tmp_path, "taskY")
        assert x["status"] == "queued" and y["status"] == "queued"

        # Wait for A's baton WS attach to complete (otherwise the cancel falls back to SIGTERM and the terminal
        # state is incomplete instead of cancelled — the command path is the semantics this case verifies)
        async def attached():
            ctx = pod.turn_manager.active_turn_by_id(a["turn_id"])
            return ctx is not None and ctx.connection is not None

        await wait_for(attached)

        # run Y (not the head) -> the preempting form + A is cancelled
        status, body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/queue/{y['queue_id']}/run"
        )
        assert status == 202
        assert body["status"] == "preempting"
        assert body["preempting_turn_id"] == a["turn_id"]
        row_a = await wait_turn(pod.store, a["turn_id"])
        assert row_a["status"] == "cancelled"

        # The selected item Y (not the head) dequeues and executes first
        turn_y = await wait_for(lambda: find_turn_by_prompt(pod.store, session_id, "taskY"))
        assert await pod.store.count_queued_tasks(session_id) == 1  # X is still in the queue
        await wait_turn(pod.store, turn_y["turn_id"])
        # The on-disk result assertion: Y consumes exactly its own script round (pinning down the round-to-turn
        # correspondence; see the script comment above — A's cancel wrap-up does not consume an extra round)
        job_y = (await pod.store.list_jobs_by_turn(turn_y["turn_id"]))[0]
        assert (
            await pod.store.get_job_response_text(turn_y["turn_id"], job_y["job_id"])
            == "Y work result"
        )
        # Y reaches a terminal state -> X dequeues
        turn_x = await wait_for(lambda: find_turn_by_prompt(pod.store, session_id, "taskX"))
        await wait_turn(pod.store, turn_x["turn_id"])
        job_x = (await pod.store.list_jobs_by_turn(turn_x["turn_id"]))[0]
        assert (
            await pod.store.get_job_response_text(turn_x["turn_id"], job_x["job_id"])
            == "X work result"
        )
        _, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert listing["total"] == 0


# ---- Withdrawal path: after a DELETE, what executes at the head is not the withdrawn item ----


@pytest.mark.asyncio
async def test_withdrawn_item_never_executes(podium_config, tmp_path) -> None:
    """A is running with the queue [B, C]: withdraw B -> after A completes, what executes at the head is C, and B
    never appears in the turn list (no leftover in the history)."""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(
        prompt_dir,
        {
            "main": [
                {"sleep": 2, "texts": ["A work result"]},
                {"texts": ["C work result"]},
            ]
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        a = await post_turn(pod, session_id, "fake", tmp_path, "first round input")
        b = await post_turn(pod, session_id, "fake2", tmp_path, "moss cloud hill violetB")
        await post_turn(pod, session_id, "fake", tmp_path, "taskC")

        status, _ = await http_json(
            "DELETE", f"{pod.base_url}/api/sessions/{session_id}/queue/{b['queue_id']}"
        )
        assert status == 204
        # Dequeued / missing -> 404
        status, _ = await http_json(
            "DELETE", f"{pod.base_url}/api/sessions/{session_id}/queue/{b['queue_id']}"
        )
        assert status == 404

        row_a = await wait_turn(pod.store, a["turn_id"])
        assert row_a["status"] == "completed"
        # What executes at the head is C, not the withdrawn B
        turn_c = await wait_for(lambda: find_turn_by_prompt(pod.store, session_id, "taskC"))
        await wait_turn(pod.store, turn_c["turn_id"])
        assert await find_turn_by_prompt(pod.store, session_id, "moss cloud hill violetB") is None
        _, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert listing["total"] == 0


# ---- Restart path: queued rows are persisted, and after a restart the startup drain executes the head automatically ----


@pytest.mark.asyncio
async def test_restart_drains_queued_head(podium_config, tmp_path) -> None:
    """Queued rows are persisted in the database (D-Q2: a row present = something is waiting): after a restart, the
    startup drain executes the head automatically for sessions that "have queued rows and nothing in flight". The
    enqueue action itself is covered by the main path; this path verifies the restart semantics (during a graceful
    shutdown the terminal hooks drain the queue, so persisted rows are used to construct a deterministic scenario)."""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"main": [{"texts": ["restart after work result"]}]})
    # Both instances share the same home (database persistence)
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        # Insert a queued row directly (the data shape that survives a restart; equivalent to enqueueing over HTTP before the restart)
        await pod.store.insert_queued_task(
            queue_id="qu_restart",
            session_id=session_id,
            provider="fake",
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "restart before of task"}],
            created_at="2026-10-26T00:00:00.000Z",
        )
        # The persistence carrier of a queued row is the database file: confirm before the restart that it really
        # exists (the first assertion is redundant but intuitive), otherwise the second instance starts with an empty
        # database and the startup drain has nothing to drain (the case loses its meaning)
        assert podium_config.home.exists()
        assert (podium_config.home / "podium.db").exists()

    # Restart: the second instance — the startup drain (after the D14 recovery) executes the head automatically
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        turn = await wait_for(
            lambda: find_turn_by_prompt(pod.store, session_id, "restart before of task")
        )
        row = await wait_turn(pod.store, turn["turn_id"])
        assert row["status"] == "completed"
        # The queued row has been dequeued and deleted
        assert await pod.store.get_queued_task("qu_restart") is None
        _, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert listing["total"] == 0
