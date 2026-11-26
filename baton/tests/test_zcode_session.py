"""Test zcode session module."""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import ProviderEntry, StartupCheckError
from baton.events import (
    EVENT_ERROR,
    EVENT_HUMAN_REQUEST,
    EVENT_HUMAN_REQUEST_CLOSED,
    EVENT_MESSAGE_CHUNK,
    EVENT_SESSION_TITLE,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    EVENT_USAGE,
)
from baton.providers.base import Binding, TurnContext
from baton.providers.zcode.resolve import ZcodeLaunch
from baton.providers.zcode.session import ZcodeProvider

TESTS_DIR = Path(__file__).parent
FAKE_APP = TESTS_DIR / "fake_agent" / "zcode_app.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
PROMPT = [{"type": "text", "text": "test prompt"}]


@pytest.fixture(autouse=True)
def isolate_builtin_table(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate builtin table."""
    from baton.providers.zcode import account as zcode_account

    monkeypatch.setattr(zcode_account, "read_builtin_table", lambda injected: None)


def make_provider(scenario: str, cli_version: str | None = None) -> ZcodeProvider:
    """Make provider."""
    entry = ProviderEntry(
        name="zcode",
        mode="zcode",
        command="zcode",
        args=["app-server", "--stdio"],
        compat_patch="none",
        missing=("image_prompt",),
    )
    provider = ZcodeProvider(entry)
    launch = ZcodeLaunch(
        argv=[sys.executable, str(FAKE_APP), "--script", str(SCENARIOS / scenario)],
        env={},
        entry="fake-zcode",
        node=None,
        cli_version=cli_version,
    )

    provider._resolve = lambda: launch  # type: ignore[method-assign]
    return provider


async def run_turn(
    provider: ZcodeProvider,
    workdir: str,
    binding: Binding | None,
    blocks: list[dict] | None = None,
) -> tuple[Any, list[Any]]:
    """Run turn."""
    session = await provider.open_session(workdir, binding)
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events: list[Any] = []
    async for event in session.prompt(turn, blocks or PROMPT):
        events.append(event)
    await session.close()
    return session, events


@pytest.fixture
def workdir(tmp_path: Path) -> str:
    """Workdir."""
    return str(tmp_path)


@pytest.fixture
def markers_path(workdir: str) -> Path:
    return Path(workdir) / "zcode_markers.txt"


@pytest.mark.asyncio
async def test_new_flow_end_to_end(workdir: str, markers_path: Path) -> None:
    """Test that new flow end to end."""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, workdir, Binding(None))

    assert session.resumed == "new"
    assert session.agent_session_id == "sess_fake_1"
    assert events[0].event == EVENT_TURN_STARTED
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"

    usage = events[-1].data["usage"]
    assert usage == {
        "input_tokens": 300,
        "output_tokens": 134,
        "cache_read_tokens": 800,
        "used": 1234,
        "size": 32000,
    }

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    roles = [(e.data["role"], e.data["content"]["text"]) for e in chunks]
    assert roles[0] == ("reasoning", "reason first")
    assert ("assistant", "hello") in roles
    assert ("assistant", ", world") in roles

    assert all(e.data["synthetic_message_id"] is False for e in chunks)

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]

    assert tools[0].data["action"] == "search"
    assert tools[0].data["title"] == "Bash"
    c1_frames = [t for t in tools if t.data["tool_call_id"] == "c1"]
    assert c1_frames[-1].data["status"] == "completed"
    assert c1_frames[-1].data["raw"]["rawOutput"] == "a.txt"

    usage_events = [e for e in events if e.event == EVENT_USAGE]
    assert usage_events and usage_events[0].data["used"] == 1234
    assert usage_events[0].data["size"] == 32000

    bg_calls = [t for t in tools if t.data["tool_call_id"].startswith("bg_agent_bg")]
    assert bg_calls and bg_calls[-1].data["status"] == "in_progress"
    assert events[-1].data["open_tool_calls"] == [bg_calls[-1].data["tool_call_id"]]

    assert markers_path.read_text(encoding="utf-8").splitlines()[0].startswith("create:yolo")


@pytest.mark.asyncio
async def test_resume_with_agent_and_thought_level(workdir: str, markers_path: Path) -> None:
    """Test that resume with agent and thought level."""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session = await provider.open_session(
        workdir, Binding("sess_prev"), agent="plan", thought_level="low"
    )
    assert session.resumed == "resume"
    assert session.agent_session_id == "sess_prev"
    await session.close()

    lines = markers_path.read_text(encoding="utf-8").splitlines()
    assert "resume:sess_prev" in lines
    assert "setMode:plan" in lines
    assert "setThoughtLevel:low" in lines
    assert "subscribe" in lines


@pytest.mark.asyncio
async def test_resume_title_read_and_turn_push(workdir: str) -> None:
    """Test that resume title read and turn push."""
    provider = make_provider("zcode_resume_title.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding("sess_prev"))
    assert session.resumed == "resume"

    assert session.initial_title() == {
        "title": "fix login timeout when",
        "source": "generated",
    }

    turn = TurnContext(session_id="cs_1", provider="zcode")
    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()

    titles = [e for e in events if e.event == EVENT_SESSION_TITLE]
    assert len(titles) == 1
    assert titles[0].data == {
        "title": "after grove frost flint river new title",
        "source": "generated",
        "previous_title": "fix login timeout when",
    }


@pytest.mark.asyncio
async def test_thought_level_out_of_range_degrades_without_raising(
    workdir: str, markers_path: Path
) -> None:
    """Test that thought level out of range degrades without raising."""
    provider = make_provider("zcode_reject_thought.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None), thought_level="max")

    assert session.thought_level_apply_error is not None
    assert "is not in the list of available values" in session.thought_level_apply_error
    assert not any(
        line.startswith("setThoughtLevel:")
        for line in markers_path.read_text(encoding="utf-8").splitlines()
    )

    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = [e async for e in session.prompt(turn, PROMPT)]
    assert events[-1].data["stop_reason"] == "end_turn"
    await session.close()


@pytest.mark.asyncio
async def test_thought_level_backend_rejection_degrades(workdir: str, markers_path: Path) -> None:
    """Test that thought level backend rejection degrades."""
    provider = make_provider("zcode_reject_thought.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None), thought_level="low")
    assert session.thought_level_apply_error is not None
    assert "the backend rejected the setting" in session.thought_level_apply_error
    assert (
        "low" in session.thought_level_apply_error and "high" in session.thought_level_apply_error
    )
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = [e async for e in session.prompt(turn, PROMPT)]
    assert events[-1].data["stop_reason"] == "end_turn"
    await session.close()


@pytest.mark.asyncio
async def test_unknown_mode_fails_startup_check(workdir: str, markers_path: Path) -> None:
    """Test that unknown mode fails startup check."""
    provider = make_provider("zcode_reject_mode.jsonl")
    await provider.start()
    with pytest.raises(StartupCheckError):
        await provider.open_session(workdir, Binding("sess_prev"), agent="no-such-mode")


@pytest.mark.asyncio
async def test_cancel_flow(workdir: str, markers_path: Path) -> None:
    """Test that cancel flow."""
    provider = make_provider("zcode_cancel.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")

    async def cancel_soon() -> None:
        await asyncio.sleep(0.05)
        await session.cancel()

    events: list[Any] = []

    async def collect() -> None:
        async for event in session.prompt(turn, PROMPT):
            events.append(event)

    await asyncio.gather(collect(), cancel_soon())
    await session.close()
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "cancelled"


@pytest.mark.asyncio
async def test_agent_crash_yields_error_and_synthetic_finish(workdir: str) -> None:
    """Test that agent crash yields error and synthetic finish."""
    provider = make_provider("zcode_crash.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = [e async for e in session.prompt(turn, PROMPT)]
    await session.close()

    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and errors[0].data["code"] == "agent_connection_lost"
    assert errors[0].data["recoverable"] is True
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "error"

    assert events[-1].data["usage"] is None


@pytest.mark.asyncio
async def test_reverse_request_answered_method_not_found(workdir: str, markers_path: Path) -> None:
    """Test that reverse request answered method not found."""
    provider = make_provider("zcode_reverse_request.jsonl")
    await provider.start()
    session, events = await run_turn(provider, workdir, Binding(None))
    assert events[-1].data["stop_reason"] == "end_turn"
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any(e.data["content"].get("text") == "continue" for e in chunks)


@pytest.mark.asyncio
async def test_noisy_stream_does_not_break_turn(workdir: str) -> None:
    """Test that noisy stream does not break turn."""
    provider = make_provider("zcode_noisy.jsonl")
    await provider.start()
    session, events = await run_turn(provider, workdir, Binding(None))

    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and errors[0].data["code"] == "agent_turn_failed"
    assert "prompt is running" in errors[0].data["message"]
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "error"

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any(e.data["content"].get("text") == "before dune wood willow ocean" for e in chunks)


@pytest.mark.asyncio
async def test_outbound_frames_omit_jsonrpc(workdir: str, markers_path: Path) -> None:
    """Test that outbound frames omit jsonrpc."""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session, _ = await run_turn(provider, workdir, Binding(None))
    await session.close()

    assert "create:yolo" in markers_path.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_image_block_dropped_with_note(workdir: str, tmp_path: Path) -> None:
    """Test that image block dropped with note."""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    blocks = [
        {"type": "text", "text": "first section"},
        {"type": "image", "data": "base64……", "mimeType": "image/png"},
        {"type": "text", "text": "second section"},
    ]
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = [e async for e in session.prompt(turn, blocks)]
    await session.close()
    assert events[-1].data["stop_reason"] == "end_turn"

    marker_file = tmp_path / "zcode_markers.txt"
    assert "send:first section\n\nsecond section" in marker_file.read_text(encoding="utf-8")
    dropped = [line for line in session._rpc.transport.stderr_tail if "image" in line]
    assert dropped


@pytest.mark.asyncio
async def test_default_model_selected_when_unbound(
    workdir: str, markers_path: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that default model selected when unbound."""

    (tmp_path / "v2").mkdir(parents=True, exist_ok=True)
    (tmp_path / "v2" / "config.json").write_text(
        json.dumps({"provider": {"account:glm": {"enabled": True, "models": {"GLM-5.3": {}}}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("ZCODE_HOME", str(tmp_path))

    provider = make_provider("zcode_no_model.jsonl")
    session = await provider.open_session(workdir, Binding(None), thought_level="high")
    assert session.model_apply_error is None
    await session.close()
    lines = markers_path.read_text(encoding="utf-8").splitlines()

    assert "setModel:account:glm\\GLM-5.3:high" in lines


@pytest.mark.asyncio
async def test_default_model_ladder_falls_back(
    workdir: str, markers_path: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that default model ladder falls back."""
    provider = make_provider("zcode_no_model_all_reject.jsonl")
    (tmp_path / "v2").mkdir(parents=True, exist_ok=True)
    (tmp_path / "v2" / "config.json").write_text(
        json.dumps({"provider": {"account:glm": {"enabled": True, "models": {"GLM-5.3": {}}}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("ZCODE_HOME", str(tmp_path))

    session = await provider.open_session(workdir, Binding(None), thought_level="max")

    assert session.model_apply_error is not None
    assert "was rejected" in session.model_apply_error

    assert session.thought_level_apply_error is not None
    await session.close()


@pytest.mark.asyncio
async def test_explicit_model_uses_requested_model(workdir: str, markers_path: Path) -> None:
    """Test that explicit model uses requested model."""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None), model="account:glm/GLM-5.3")
    assert session.model_apply_error is None
    await session.close()
    lines = markers_path.read_text(encoding="utf-8").splitlines()

    assert "setModel:account:glm\\GLM-5.3:-" in lines


@pytest.mark.asyncio
async def test_explicit_model_with_thought_level(workdir: str, markers_path: Path) -> None:
    """Test that explicit model with thought level."""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session = await provider.open_session(
        workdir, Binding(None), thought_level="high", model="account:glm/GLM-5.3"
    )
    assert session.model_apply_error is None
    assert session.thought_level_apply_error is None
    await session.close()
    lines = markers_path.read_text(encoding="utf-8").splitlines()
    assert "setModel:account:glm\\GLM-5.3:high" in lines


@pytest.mark.asyncio
async def test_explicit_model_malformed_id_degrades(workdir: str) -> None:
    """Test that explicit model malformed id degrades."""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None), model="glm-5.3")
    assert session.model_apply_error is not None
    assert "must look like provider_id/model_id" in session.model_apply_error
    await session.close()


@pytest.mark.asyncio
async def test_explicit_model_all_rejected_degrades(workdir: str, markers_path: Path) -> None:
    """Test that explicit model all rejected degrades."""
    provider = make_provider("zcode_no_model_all_reject.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None), model="account:glm/GLM-5.3")
    assert session.model_apply_error is not None
    assert "account:glm/GLM-5.3" in session.model_apply_error
    assert "was rejected" in session.model_apply_error
    await session.close()


def test_serve_zcode_builtin_branches(tmp_path: Path) -> None:
    """Test that serve zcode builtin branches."""
    from baton.providers.zcode.session import _serve_zcode_builtin

    answer = _serve_zcode_builtin(
        "session/requestRuntimePreferences", {"scope": "runtime-materialization"}, None, tmp_path
    )
    assert answer == {"nativeSearchEnhancementsEnabled": False}

    answer = _serve_zcode_builtin(
        "interaction/requestProviderRuntimeHeaders",
        {"modelSelection": {"providerId": "account:bigmodel-individual-coding-plan"}},
        None,
        tmp_path,
    )
    assert answer["headersApplied"] is False
    assert "errorMessage" in answer

    with pytest.raises(LookupError):
        _serve_zcode_builtin("interaction/mysteryMethod", {}, None, tmp_path)


def test_serve_zcode_builtin_auto_resolution_flag(tmp_path: Path) -> None:
    """Test that serve zcode builtin auto resolution flag."""
    from baton.providers.zcode.session import _serve_zcode_builtin

    answer = _serve_zcode_builtin(
        "session/requestRuntimePreferences",
        {"scope": "runtime-materialization"},
        None,
        tmp_path,
        "3.17.2",
    )
    assert answer == {
        "nativeSearchEnhancementsEnabled": False,
        "askUserQuestionAutoResolutionEnabled": False,
    }

    for version in ("3.15.3", "3.18.0", None):
        answer = _serve_zcode_builtin(
            "session/requestRuntimePreferences", {}, None, tmp_path, version
        )
        assert answer == {"nativeSearchEnhancementsEnabled": False}

    answer = _serve_zcode_builtin(
        "interaction/requestProviderRuntimeHeaders", {}, None, tmp_path, "3.17.2"
    )
    assert answer["headersApplied"] is False


@pytest.mark.asyncio
async def test_runtime_preferences_flag_reaches_backend(workdir: str) -> None:
    """Test that runtime preferences flag reaches backend."""
    for cli_version, expect_flag in (("3.17.2", True), (None, False)):
        capture_path = Path(workdir) / "rp_capture.txt"
        capture_path.unlink(missing_ok=True)
        provider = make_provider("zcode_runtime_prefs.jsonl", cli_version=cli_version)
        session, _events = await run_turn(provider, workdir, Binding(None))
        await session.close()
        record = json.loads(capture_path.read_text(encoding="utf-8"))
        assert record["method"] == "session/requestRuntimePreferences"

        response = record["response"]["result"]
        assert response["nativeSearchEnhancementsEnabled"] is False
        if expect_flag:
            assert response["askUserQuestionAutoResolutionEnabled"] is False
        else:
            assert "askUserQuestionAutoResolutionEnabled" not in response


@pytest.mark.asyncio
async def test_question_self_resolved_reports_closed_event(workdir: str) -> None:
    """Test that question self resolved reports closed event."""
    provider = make_provider("zcode_question_self_resolved.jsonl")
    session, events = await run_turn(provider, workdir, Binding(None))
    await session.close()

    by_type = [e.event for e in events]
    assert by_type[-1] == EVENT_TURN_FINISHED
    request_events = [e for e in events if e.event == EVENT_HUMAN_REQUEST]
    closed_events = [e for e in events if e.event == EVENT_HUMAN_REQUEST_CLOSED]
    assert len(request_events) == 1 and len(closed_events) == 1

    request_index = by_type.index(EVENT_HUMAN_REQUEST)
    tool_done_index = max(
        i
        for i, e in enumerate(events)
        if e.event == EVENT_TOOL_CALL
        and e.data.get("title") == "AskUserQuestion"
        and e.data.get("status") == "completed"
    )
    closed_index = by_type.index(EVENT_HUMAN_REQUEST_CLOSED)
    assert request_index < tool_done_index < closed_index
    assert closed_events[0].data == {
        "request_id": request_events[0].data["request_id"],
        "reason": "agent_self_resolved",
    }

    capture = json.loads((Path(workdir) / "self_resolved_capture.txt").read_text(encoding="utf-8"))
    assert capture["response"]["result"] == {"action": "decline"}

    assert events[-1].data["stop_reason"] == "end_turn"
