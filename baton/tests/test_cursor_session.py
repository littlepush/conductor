"""Test cursor session module."""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import CATALOG, ProviderEntry, StartupCheckError
from baton.events import (
    EVENT_ERROR,
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
)
from baton.providers.base import Binding, TurnContext
from baton.providers.cursor.session import CursorProvider, CursorSession
from baton.providers.registry import build_provider

TESTS_DIR = Path(__file__).parent
FAKE_CLI = TESTS_DIR / "fixtures" / "cursor" / "fake_cursor_agent.py"
WORKDIR = str(TESTS_DIR)
CTX = TurnContext(session_id="cs_cursor", provider="cursor-test")


def make_entry(**overrides: Any) -> ProviderEntry:
    """Make entry."""
    fields: dict[str, Any] = {
        "name": "cursor-test",
        "mode": "cursor",
        "command": sys.executable,
        "args": [str(FAKE_CLI)],
    }
    fields.update(overrides)
    return ProviderEntry(**fields)


async def run_turn(
    entry: ProviderEntry,
    prompt: str = "hello",
    *,
    binding: Binding | None = None,
    agent: str | None = None,
    thought_level: str | None = None,
    model: str | None = None,
    cancel_after: float | None = None,
):
    """Run turn."""
    provider = CursorProvider(entry)
    await provider.start()
    session = await provider.open_session(
        WORKDIR, binding, agent=agent, thought_level=thought_level, model=model
    )
    events: list[Any] = []

    async def collect() -> None:
        async for event in session.prompt(CTX, [{"type": "text", "text": prompt}]):
            events.append(event)

    task = asyncio.create_task(collect())
    if cancel_after is not None:
        await asyncio.sleep(cancel_after)
        await session.cancel()
    await asyncio.wait_for(task, timeout=30)
    await session.close()
    return session, events


def by_event(events: list[Any], name: str) -> list[Any]:
    return [e for e in events if e.event == name]


def test_registry_routes_cursor() -> None:
    """Test that registry routes cursor."""
    provider = build_provider(CATALOG["cursor"])
    assert isinstance(provider, CursorProvider)
    assert CATALOG["cursor"].mode == "cursor"
    assert CATALOG["cursor"].auth_method == "cursor_login"
    assert CATALOG["cursor"].metadata_collectors == ("acp", "cursor-fs")


def test_fidelity_full() -> None:
    """Test that fidelity full."""
    from baton.catalog import fidelity_of
    from baton.events import FIDELITY_FULL

    assert fidelity_of(CATALOG["cursor"]) == FIDELITY_FULL


def test_unknown_agent_rejected() -> None:
    """Test that unknown agent rejected."""

    async def go() -> None:
        provider = CursorProvider(make_entry())
        await provider.start()
        await provider.open_session(WORKDIR, None, agent="yolo")

    with pytest.raises(StartupCheckError):
        asyncio.run(go())


def test_full_turn_events_and_usage() -> None:
    """Test that full turn events and usage."""
    session, events = asyncio.run(run_turn(make_entry()))
    assert by_event(events, EVENT_TURN_STARTED)
    assert by_event(events, EVENT_MESSAGE_CHUNK)
    tool_calls = by_event(events, EVENT_TOOL_CALL)
    assert tool_calls, "teal hazel marsh sky"
    finished = by_event(events, EVENT_TURN_FINISHED)
    assert len(finished) == 1
    data = finished[0].data
    assert data["stop_reason"] == "end_turn"
    assert data["usage"] == {
        "input_tokens": 198,
        "output_tokens": 32,
        "cache_read_tokens": 14336,
        "cache_write_tokens": 0,
        "reasoning_output_tokens": 30,
    }
    assert data["open_tool_calls"] == []
    assert session.agent_session_id == "fake-sid-0001"
    assert session.resumed == "new"

    assert events[0].event == EVENT_TURN_STARTED
    assert events[-1].event == EVENT_TURN_FINISHED


def test_shell_tool_action_execute() -> None:
    """Test that shell tool action execute."""
    _, events = asyncio.run(run_turn(make_entry()))
    shell = [
        e
        for e in by_event(events, EVENT_TOOL_CALL)
        if e.data.get("raw", {}).get("rawInput", {}).get("command") == "ls -la"
    ]
    assert shell
    assert shell[-1].data["action"] == "execute"
    assert shell[-1].data["status"] == "completed"


def test_edit_tool_action_and_diff_content() -> None:
    """Test that edit tool action and diff content."""
    _, events = asyncio.run(run_turn(make_entry()))
    edit = [
        e for e in by_event(events, EVENT_TOOL_CALL) if e.data.get("title", "").startswith("Edit ")
    ]
    assert edit
    assert edit[-1].data["action"] == "edit_file"
    assert edit[-1].data["targets"] == ["/tmp/fake/hello.txt"]
    assert edit[-1].data["content"][0]["type"] == "diff"


# ---- binding / resume ----


def test_resume_binding_passes_flag(tmp_path: Path) -> None:
    """Test that resume binding passes flag."""
    argv_file = tmp_path / "argv.json"
    import os

    os.environ["FAKE_ARGV_FILE"] = str(argv_file)
    try:
        session, events = asyncio.run(run_turn(make_entry(), binding=Binding("old-sid-42")))
    finally:
        os.environ.pop("FAKE_ARGV_FILE", None)
    argv = json.loads(argv_file.read_text())
    assert argv[:2] == ["--resume", "old-sid-42"]
    assert session.resumed == "resume"
    assert session.agent_session_id == "fake-sid-0001"
    assert by_event(events, EVENT_TURN_FINISHED)[0].data["stop_reason"] == "end_turn"


def test_mode_param_passed(tmp_path: Path) -> None:
    """Test that mode param passed."""
    argv_file = tmp_path / "argv.json"
    import os

    os.environ["FAKE_ARGV_FILE"] = str(argv_file)
    try:
        asyncio.run(run_turn(make_entry(), agent="plan"))
    finally:
        os.environ.pop("FAKE_ARGV_FILE", None)
    argv = json.loads(argv_file.read_text())
    assert argv[:2] == ["--mode", "plan"]


def test_model_param_passed(tmp_path: Path) -> None:
    """Test that model param passed."""
    argv_file = tmp_path / "argv.json"
    import os

    os.environ["FAKE_ARGV_FILE"] = str(argv_file)
    try:
        asyncio.run(run_turn(make_entry(), model="grok-4.7[fast=true]"))
    finally:
        os.environ.pop("FAKE_ARGV_FILE", None)
    argv = json.loads(argv_file.read_text())
    assert argv[:2] == ["--model", "grok-4.7[fast=true]"]


def test_thought_level_degrades() -> None:
    """Test that thought level degrades."""
    session, events = asyncio.run(run_turn(make_entry(), thought_level="high"))
    assert session.thought_level_apply_error and session.thought_level_apply_error.startswith(
        "thought_level_apply_failed:"
    )
    assert by_event(events, EVENT_TURN_FINISHED)[0].data["stop_reason"] == "end_turn"


def test_crash_is_error() -> None:
    """Test that crash is error."""
    _, events = asyncio.run(run_turn(make_entry(args=[str(FAKE_CLI), "--scenario", "crash"])))
    finished = by_event(events, EVENT_TURN_FINISHED)[0]
    assert finished.data["stop_reason"] == "error"
    errors = by_event(events, EVENT_ERROR)
    assert errors and errors[0].data["code"] == "agent_connection_lost"


def test_result_error_subtype_is_error() -> None:
    """Test that result error subtype is error."""
    _, events = asyncio.run(run_turn(make_entry(args=[str(FAKE_CLI), "--scenario", "error"])))
    finished = by_event(events, EVENT_TURN_FINISHED)[0]
    assert finished.data["stop_reason"] == "error"
    errors = by_event(events, EVENT_ERROR)
    assert errors and errors[0].data["code"] == "agent_turn_failed"
    assert "fake failure" in errors[0].data["message"]


def test_cancel_is_cancelled() -> None:
    """Test that cancel is cancelled."""
    _, events = asyncio.run(
        run_turn(
            make_entry(args=[str(FAKE_CLI), "--scenario", "hang"]),
            cancel_after=0.5,
        )
    )
    finished = by_event(events, EVENT_TURN_FINISHED)[0]
    assert finished.data["stop_reason"] == "cancelled"


def test_human_request_always_false() -> None:
    """Test that human request always false."""

    async def go() -> bool:
        provider = CursorProvider(make_entry())
        await provider.start()
        session = await provider.open_session(WORKDIR, None)
        await session.close()
        return session.resolve_human_request("r1", "answer", "a", "t", None)

    assert asyncio.run(go()) is False


def test_agent_info_capability_summary() -> None:
    """Test that agent info capability summary."""
    session: CursorSession = asyncio.run(  # type: ignore[assignment]
        _open_session(make_entry())
    )
    summary = session.agent_info.capability_summary()
    assert "stream-json" in summary


async def _open_session(entry: ProviderEntry) -> CursorSession:
    provider = CursorProvider(entry)
    await provider.start()
    session = await provider.open_session(WORKDIR, None)
    await session.close()
    return session
