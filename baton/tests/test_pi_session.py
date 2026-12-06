"""Integration tests for the Pi provider using a deterministic RPC child."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from baton.catalog import StartupCheckError, apply_override, resolve
from baton.providers.base import Binding, TurnContext
from baton.providers.pi.session import PiProvider, _validate_args

FAKE_PI = Path(__file__).parent / "fixtures" / "pi" / "fake_pi.py"


def fake_entry():
    """Build a Pi catalog entry that launches the test process."""
    return replace(resolve("pi"), command=str(FAKE_PI))


@pytest.mark.asyncio
async def test_pi_session_streams_and_resumes_exact_file(tmp_path: Path):
    provider = PiProvider(fake_entry())
    await provider.start()
    first = await provider.open_session(str(tmp_path), Binding(None))
    events = [
        event
        async for event in first.prompt(
            TurnContext(session_id="turn-1", provider="pi"),
            [{"type": "text", "text": "event-first"}],
        )
    ]
    session_file = first.agent_session_id
    await first.close()

    assert events[0].event == "turn_started"
    chunks = [event for event in events if event.event == "message_chunk"]
    assert [event.data["role"] for event in chunks] == ["reasoning", "assistant", "assistant"]
    assert (
        "".join(
            event.data["content"]["text"] for event in chunks if event.data["role"] == "assistant"
        )
        == "hello from pi"
    )
    finished = events[-1]
    assert finished.event == "turn_finished"
    assert finished.data["stop_reason"] == "end_turn"
    assert finished.data["usage"]["total_tokens"] == 45

    resumed = await provider.open_session(str(tmp_path), Binding(session_file))
    assert resumed.resumed == "resume"
    assert resumed.agent_session_id == session_file
    await resumed.close()


@pytest.mark.asyncio
async def test_pi_session_forwards_dialog_and_accepts_exact_choice(tmp_path: Path):
    provider = PiProvider(fake_entry())
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    stream = session.prompt(
        TurnContext(session_id="turn-dialog", provider="pi"),
        [{"type": "text", "text": "ask"}],
    )
    events = []
    async for event in stream:
        events.append(event)
        if event.event == "human_request":
            assert session.resolve_human_request(event.data["request_id"], "answer", "Yes", "")
    await session.close()

    assert any(event.event == "human_request" for event in events)
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_pi_cancel_finishes_cancelled(tmp_path: Path):
    provider = PiProvider(fake_entry())
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    stream = session.prompt(
        TurnContext(session_id="turn-cancel", provider="pi"),
        [{"type": "text", "text": "ask"}],
    )
    events = []
    async for event in stream:
        events.append(event)
        if event.event == "human_request":
            await session.cancel()
    await session.close()
    assert events[-1].data["stop_reason"] == "cancelled"


def test_pi_rejects_adapter_owned_extra_args():
    with pytest.raises(StartupCheckError, match="managed by Baton"):
        _validate_args(["--mode", "rpc", "--session", "/tmp/not-allowed"])
    with pytest.raises(StartupCheckError, match="managed by Baton"):
        _validate_args(["--mode", "rpc", "--no-session"])
    with pytest.raises(StartupCheckError, match="managed by Baton"):
        apply_override(resolve("pi"), {"extra_args": ["--session=/tmp/not-allowed"]})
