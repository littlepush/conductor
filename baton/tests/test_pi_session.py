"""Integration tests for the Pi provider using a deterministic RPC child."""

from __future__ import annotations

import asyncio
import time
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
async def test_pi_handled_prompt_drains_events_through_settlement(tmp_path: Path):
    provider = PiProvider(fake_entry())
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    events = [
        event
        async for event in session.prompt(
            TurnContext(session_id="turn-handled", provider="pi"),
            [{"type": "text", "text": "handled-work"}],
        )
    ]
    await session.close()

    assistant_text = "".join(
        event.data["content"]["text"]
        for event in events
        if event.event == "message_chunk" and event.data["role"] == "assistant"
    )
    assert assistant_text == "handled output"
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_pi_dialog_without_native_id_fails_the_turn(tmp_path: Path):
    provider = PiProvider(fake_entry())
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    events = [
        event
        async for event in session.prompt(
            TurnContext(session_id="turn-missing-dialog-id", provider="pi"),
            [{"type": "text", "text": "missing-dialog-id"}],
        )
    ]
    await session.close()

    errors = [event for event in events if event.event == "error"]
    assert len(errors) == 1
    assert errors[0].data["code"] == "agent_error"
    assert "no nonempty id" in errors[0].data["message"]
    assert events[-1].data["stop_reason"] == "error"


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
async def test_pi_continuation_auto_dismisses_only_two_repeated_questions(tmp_path: Path):
    provider = PiProvider(fake_entry())
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    events = []
    async for event in session.prompt(
        TurnContext(session_id="turn-continuation", provider="pi"),
        [{"type": "text", "text": "continuation-start"}],
    ):
        events.append(event)
        if event.event != "human_request":
            continue
        human_count = sum(item.event == "human_request" for item in events)
        if human_count == 1:
            assert session.resolve_human_request(
                event.data["request_id"],
                "answer",
                "Yes",
                "additional instructions",
            )
        else:
            assert session.resolve_human_request(event.data["request_id"], "answer", "Yes", "")
    await session.close()

    human_requests = [event for event in events if event.event == "human_request"]
    assert [event.data["title"] for event in human_requests] == [
        "Continue?",
        "Choose target?",
        "Continue?",
    ]
    user_chunks = [
        event for event in events if event.event == "message_chunk" and event.data["role"] == "user"
    ]
    assert [event.data["content"]["text"] for event in user_chunks] == [
        "Yes\nadditional instructions"
    ]
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_pi_dialog_timeout_starts_when_record_is_received(tmp_path: Path):
    provider = PiProvider(fake_entry())
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    turn = TurnContext(session_id="turn-timeout", provider="pi")
    session._handle_ui_record(
        {
            "type": "extension_ui_request",
            "id": "native-timeout",
            "method": "confirm",
            "title": "Continue?",
            "timeout": 5,
        },
        turn,
        None,
    )

    time.sleep(0.02)
    await asyncio.sleep(0.01)

    closed = session._closed_requests.get_nowait()
    assert closed.title == "Continue?"
    assert not session.resolve_human_request(closed.request_id, "answer", "Yes", "")
    await session.close()


@pytest.mark.asyncio
async def test_pi_dialog_does_not_send_answer_after_native_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    provider = PiProvider(fake_entry())
    await provider.start()
    session = await provider.open_session(str(tmp_path), Binding(None))
    responses: list[tuple[str, dict]] = []

    async def record_response(request_id: str, **fields: object) -> None:
        responses.append((request_id, fields))

    monkeypatch.setattr(session._rpc, "send_extension_response", record_response)
    session._handle_ui_record(
        {
            "type": "extension_ui_request",
            "id": "native-late-answer",
            "method": "confirm",
            "title": "Continue?",
            "timeout": 100,
        },
        TurnContext(session_id="turn-late-answer", provider="pi"),
        None,
    )
    await asyncio.sleep(0)
    request = session._human_gate.pending_questions()[0]
    assert session.resolve_human_request(request.request_id, "answer", "Yes", "")

    time.sleep(0.15)
    await asyncio.sleep(0.01)

    assert responses == []
    assert session._closed_requests.get_nowait() == request
    await session.close()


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
