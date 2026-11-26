"""e2e: the real baton + fake agent full chain (design doc §10 S1 deliverable).

The chain: podium (an in-process instance) -> spawn the real baton (the binary inside the uv venv) ->
the fake agent (via the HOME override: .config/baton/baton.toml under a temporary HOME points opencode's
command at the fake_agent script) -> the token takes effect through env injection -> attach / prompt
timing / the event stream / the binding write-back / the exit-code reconciliation all go through the real
channel.

Assertions (the pass criteria): a complete turn runs through, and events / turns / bindings are persisted
correctly; an unknown agent is rejected by the real baton (exit 2 -> turn failed).
"""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

from conftest import make_session, running_podium

TESTS_DIR = Path(__file__).parent  # podium/tests/e2e
REPO_ROOT = Path(__file__).parents[3]  # the repository root
BATON_TESTS_DIR = REPO_ROOT / "baton" / "tests"
FAKE_AGENT = BATON_TESTS_DIR / "fake_agent" / "agent.py"
NEW_FLOW = BATON_TESTS_DIR / "fixtures" / "scenarios" / "new_flow.jsonl"
TURN_TIMEOUT = 60.0


def baton_executable() -> Path:
    """The baton binary inside the uv venv (the same directory as sys.executable under uv run pytest)."""
    candidate = Path(sys.executable).parent / "baton"
    if not candidate.exists():
        pytest.skip(
            "baton cloud moon cloud grove file forest fern coral shore environment ( first uv sync)"
        )
    return candidate


def build_fake_home(tmp_path: Path) -> Path:
    """Build a temporary HOME whose override points opencode's command at the fake_agent.

    A catalog entry's args=["acp"] always come first (the override only appends), the fake_agent uses itself as the
    command (its shebang makes it directly executable), and the extra "acp" positional argument is absorbed by its
    hidden _ignore parameter.
    """
    # Pre-assertion: the override target must exist and be executable — otherwise baton silently falls back to the
    # real agent, and the e2e fails by mistake in an environment without opencode / passes falsely in one with opencode
    assert FAKE_AGENT.is_file(), f"fake_agent missing:{FAKE_AGENT}"
    assert os.access(FAKE_AGENT, os.X_OK), (
        f"fake_agent vale wood fog willow (e2e rose hazel forest cloud ):{FAKE_AGENT}"
    )
    home = tmp_path / "agent-home"
    config_dir = home / ".config" / "baton"
    config_dir.mkdir(parents=True)
    config_file = config_dir / "baton.toml"
    config_file.write_text(
        "[providers.opencode]\n"
        f'command = "{FAKE_AGENT}"\n'
        f'extra_args = ["--script", "{NEW_FLOW}"]\n',
        encoding="utf-8",
    )
    # The override file is on disk (a necessary condition for the HOME override to take effect)
    assert config_file.is_file() and config_file.stat().st_size > 0
    return home


def publish_kwargs(session_id: str, workdir: str) -> dict:
    return {
        "session_id": session_id,
        "provider": "opencode",
        "workdir": workdir,
        "prompt_blocks": [
            {
                "type": "text",
                "text": "the README pine brook hill wave step spring sand brook linden",
            }
        ],
    }


async def wait_terminal(pod, turn_id: str, timeout: float = TURN_TIMEOUT):
    """Poll until the turn reaches a terminal state (the baton child process exits and the reconciliation completes)."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        row = await pod.store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.1)
    raise AssertionError(f"turn {turn_id} not in {timeout}s reach a terminal state")


@pytest.mark.asyncio
async def test_full_turn_with_real_baton(podium_config, tmp_path) -> None:
    """A complete turn: publish -> the real baton (token injection) -> the event stream -> reconciliation persistence."""
    fake_home = build_fake_home(tmp_path)
    workdir = tmp_path / "project"
    workdir.mkdir()
    # The spawn injects the HOME override (the fake agent takes over the opencode provider); baton uses the real binary
    from dataclasses import replace

    config = replace(podium_config, baton_exec=str(baton_executable()))
    async with running_podium(config, spawn_env={"HOME": str(fake_home)}) as pod:
        session_id = await make_session(
            pod.store, default_provider="opencode", default_workdir=str(workdir)
        )
        ctx = await pod.turn_manager.publish_turn(**publish_kwargs(session_id, str(workdir)))
        assert ctx.task is not None
        row = await wait_terminal(pod, ctx.turn_id)

        # Reconciliation: baton exit 0 + turn_finished(end_turn) -> completed
        assert row["status"] == "completed"
        assert row["stop_reason"] == "end_turn"
        assert row["exit_code"] == 0
        assert row["started_at"] is not None
        assert row["finished_at"] is not None
        # The attach info is persisted (the real baton's instance / version / provider session id)
        assert row["baton_instance"] and row["baton_instance"].startswith("baton@")
        assert row["agent_session_id"] == "sess_fake_1"
        # The binding write-back (baton via PUT, carrying the token, through the real binding endpoint)
        assert await pod.store.get_binding(session_id, "opencode") == "sess_fake_1"
        # The event stream persisted: user_input first (podium writes it to the database at
        # publish time), session_started afterwards, final_response last (written at finalize,
        # after turn_finished), containing tool calls and chunks
        events = await pod.store.get_events(ctx.turn_id)
        types = [e["event"] for e in events]
        assert types[0] == "user_input"
        assert types[1] == "session_started"
        assert types[-2] == "turn_finished"
        assert types[-1] == "final_response"

        assert "tool_call" in types
        # user_input / final_response first-class events (2026-11-03 event model finalized)
        first = events[0]
        assert first["payload_json"] is not None
        first_envelope = json.loads(first["payload_json"])
        assert first_envelope["event"] == "user_input"
        assert (
            first_envelope["data"]["text"]
            == "the README pine brook hill wave step spring sand brook linden"
        )
        assert first["step_id"] == "_main"
        assert events[-2]["event"] == "turn_finished"
        # The aggregation persisted (S3): the user prompt first, a synthesized reasoning row + a directly supplied assistant row
        messages, total = await pod.store.list_messages_by_turn(ctx.turn_id, 50, 0)
        assert total == 3
        assert messages[0]["role"] == "user"
        assert messages[0]["origin"] == "podium"
        # reasoning: no messageId -> synthesized by baton (synthetic true), the thought chunks concatenated
        reasoning = messages[1]
        assert reasoning["role"] == "reasoning"
        assert reasoning["message_id"] == "baton_000001"
        assert reasoning["synthetic_message_id"] == 1
        assert reasoning["content_text"] == "review first"
        # assistant: the message_id m9 supplied directly by the agent -> synthetic false; the chunks concatenate into the full string
        assistant = messages[2]
        assert assistant["role"] == "assistant"
        assert assistant["origin"] == "agent"
        assert assistant["message_id"] == "m9"
        assert assistant["synthetic_message_id"] == 0
        assert assistant["content_text"] == "completed"
        assert assistant["started_at"] is not None
        assert assistant["ended_at"] is not None
        # The tool call exists only as an event (the tool_calls table has been removed): the
        # event stream is append-only (the same tool_call_id reports one snapshot per state
        # change; the client merges by id), and the last one is the terminal state
        tool_events = [e for e in events if e["event"] == "tool_call"]
        assert len(tool_events) >= 1
        tool_payload = json.loads(tool_events[-1]["payload_json"])["data"]
        assert tool_payload["tool_call_id"] == "t1"
        assert tool_payload["status"] == "completed"
        assert tool_payload["action"] == "read_file"
        # The token is in no raw event payload (the token is never persisted)
        assert ctx.token not in "".join(e["payload_json"] for e in events)
        # final_response first-class event: after turn_finished, same-source as the turn row's reply
        final_events = [e for e in events if e["event"] == "final_response"]
        assert len(final_events) == 1
        assert json.loads(final_events[0]["payload_json"])["data"]["text"] == "completed"
        assert final_events[0]["seq"] > tool_events[0]["seq"]


@pytest.mark.asyncio
async def test_thought_level_passthrough_with_real_baton(podium_config, tmp_path) -> None:
    """thought_level (design D5/D7): publishing with a value -> the spawn argv passes it through to the real baton in
    the equals form -> the turn detail and the WS turn frames echo the field; the fake agent lacks this option ->
    baton degrades without blocking, the turn is still completed, and the event stream contains
    thought_level_apply_failed."""
    fake_home = build_fake_home(tmp_path)
    workdir = tmp_path / "project"
    workdir.mkdir()
    from dataclasses import replace

    config = replace(podium_config, baton_exec=str(baton_executable()))

    class FrameCapture:
        """A bus subscriber stand-in: collects frames into a list (for the WS turn frame assertions)."""

        def __init__(self) -> None:
            from podium.bus import Subscriber

            self._subscriber = Subscriber(maxsize=100, on_overflow=lambda: None)
            self.frames: list[dict] = []

        async def drain(self) -> list[dict]:
            while not self._subscriber.queue.empty():
                self.frames.append(self._subscriber.queue.get_nowait())
            return self.frames

    async with running_podium(config, spawn_env={"HOME": str(fake_home)}) as pod:
        session_id = await make_session(
            pod.store, default_provider="opencode", default_workdir=str(workdir)
        )
        capture = FrameCapture()
        pod.bus.subscribe(subscriber=capture._subscriber, session_id=session_id, sub_id="cap-tl")
        kwargs = publish_kwargs(session_id, str(workdir))
        kwargs["thought_level"] = "low"
        ctx = await pod.turn_manager.publish_turn(**kwargs)
        assert ctx.task is not None
        row = await wait_terminal(pod, ctx.turn_id)

        # The degradation does not block (D4): the fake agent lacks the thought_level option, and the turn is still completed
        assert row["status"] == "completed"
        assert row["exit_code"] == 0
        # The detail echoes the published value (turns.thought_level lands in the column, passed through by SELECT *)
        assert row["thought_level"] == "low"
        # The event stream contains the degradation error (before session_started) and session_started
        events = await pod.store.get_events(ctx.turn_id)
        types = [e["event"] for e in events]
        assert "error" in types
        assert types.index("error") < types.index("session_started")
        assert "turn_finished" in types

        # The WS turn frames (the bus fan-out shares the source with the WS) contain the thought_level field
        frames = await capture.drain()
        turn_frames = [f for f in frames if f.get("frame") == "turn"]
        assert turn_frames, "brook willow sky fir turn frame"
        assert all("thought_level" in f["turn"] for f in turn_frames)
        assert turn_frames[-1]["turn"]["thought_level"] == "low"


@pytest.mark.asyncio
async def test_unknown_agent_rejected_by_real_baton(podium_config, tmp_path) -> None:
    """An unknown agent: the real baton's startup self-check fails (exit 2) -> turn failed(startup_check_failed)."""
    fake_home = build_fake_home(tmp_path)
    workdir = tmp_path / "project"
    workdir.mkdir()
    from dataclasses import replace

    config = replace(podium_config, baton_exec=str(baton_executable()))
    async with running_podium(config, spawn_env={"HOME": str(fake_home)}) as pod:
        session_id = await make_session(
            pod.store, default_provider="opencode", default_workdir=str(workdir)
        )
        kwargs = publish_kwargs(session_id, str(workdir))
        kwargs["agent"] = "no-such-agent"
        ctx = await pod.turn_manager.publish_turn(**kwargs)
        assert ctx.task is not None
        row = await wait_terminal(pod, ctx.turn_id)
        assert row["status"] == "failed"
        assert row["error_code"] == "startup_check_failed"
        assert row["exit_code"] == 2
